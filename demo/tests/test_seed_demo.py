import io
import os
import subprocess
import sys

import pytest
from axes.models import AccessAttempt
from django.conf import settings
from django.core.files import File
from django.core.management import CommandError, call_command
from django.test import Client
from django.urls import reverse
from PIL import Image

from accounts.models import AccountAction, AccountStatusChange, User
from accounts.services import disable_customer, enable_customer
from catalog.images import validate_product_image
from catalog.models import Product, StockStatus, stock_status
from demo.seed import (
    DEMO_ACCOUNTS,
    DEMO_IMAGE_DIR,
    DEMO_ORDERS,
    DEMO_PRODUCTS,
    DISABLED_DEMO_EMAIL,
    DISABLED_DEMO_REASON,
    LOCKOUT_DEMO_EMAIL,
    OVERRIDE_CUSTOMER_MESSAGE,
    OVERRIDE_REASON,
    REENABLED_DEMO_REASON,
    STORE_CANCEL_REASON,
    demo_order_units,
    stock_history_for,
)
from orders.models import Order
from stock.models import ORDER_KINDS, MovementKind, StockMovement

pytestmark = pytest.mark.django_db

OWNER, STAFF, ALEX = DEMO_ACCOUNTS[0], DEMO_ACCOUNTS[1], DEMO_ACCOUNTS[2]


def seed() -> str:
    out = io.StringIO()
    call_command("seed_demo", stdout=out)
    return out.getvalue()


# --- What it creates --------------------------------------------------------------


def test_seed_creates_demo_accounts_with_the_right_roles():
    seed()
    owner = User.objects.get(email=OWNER.email)
    staff = User.objects.get(email=STAFF.email)
    customers = User.objects.filter(is_staff=False, email__endswith="@buffshop.test")
    assert owner.is_superuser and owner.is_staff
    assert staff.is_staff and not staff.is_superuser
    assert customers.count() == 4
    for account in DEMO_ACCOUNTS:
        assert User.objects.get(email=account.email).check_password(account.password)


def test_seed_creates_about_fifteen_products_with_every_stock_status():
    seed()
    active = list(Product.objects.active())
    assert len(active) == 15
    statuses = {p.stock_status for p in active}
    assert statuses == {StockStatus.IN_STOCK, StockStatus.LOW_STOCK, StockStatus.OUT_OF_STOCK}
    assert {p.category.name for p in active} == {"Textbook", "Merchandise", "Lab Kit"}
    assert Product.objects.filter(is_active=False).count() == 1


def test_seed_prints_the_demo_logins():
    output = seed()
    assert "DEVELOPMENT ONLY" in output
    for account in DEMO_ACCOUNTS:
        assert account.email in output
        assert account.password in output


# --- Idempotency and protecting existing data -----------------------------------


def test_running_twice_creates_no_duplicates():
    seed()
    counts = (User.objects.count(), Product.objects.count())
    output = seed()
    assert (User.objects.count(), Product.objects.count()) == counts
    assert "0 created, 16 already there" in output


def test_rerun_never_overwrites_stock_or_reactivates_products():
    seed()
    hoodie = Product.objects.get(title="Buff Hoodie – Small")
    Product.objects.filter(pk=hoodie.pk).update(stock=99, is_active=False)
    discontinued = Product.objects.get(is_active=False, title__contains="discontinued")

    seed()

    hoodie.refresh_from_db()
    discontinued.refresh_from_db()
    assert hoodie.stock == 99
    assert hoodie.is_active is False
    assert discontinued.is_active is False


def test_rerun_never_overwrites_an_existing_superuser_password():
    User.objects.create_superuser(
        OWNER.email, "Developers-Own-Secret-9", first_name="Real", last_name="Owner"
    )
    output = seed()
    owner = User.objects.get(email=OWNER.email)
    assert owner.check_password("Developers-Own-Secret-9")
    assert owner.first_name == "Real"
    assert OWNER.password not in output
    assert "password was changed, not shown" in output


def test_rerun_shows_superuser_password_only_while_it_is_still_the_demo_one():
    seed()
    assert OWNER.password in seed()


def test_rerun_resets_designated_demo_accounts_only():
    seed()
    alex = User.objects.get(email=ALEX.email)
    alex.set_password("Changed-By-Tester-1")
    alex.first_name = "Changed"
    alex.save()
    outsider = User.objects.create_user(
        "dev@example.edu", "Developer-Keeps-This-1", first_name="Dev", last_name="Person"
    )

    seed()

    alex.refresh_from_db()
    outsider.refresh_from_db()
    assert alex.check_password(ALEX.password)
    assert alex.first_name == ALEX.first_name
    assert outsider.check_password("Developer-Keeps-This-1")


def test_demo_email_that_belongs_to_a_superuser_is_skipped():
    User.objects.create_superuser(
        STAFF.email, "Promoted-Secret-77", first_name="Promoted", last_name="Person"
    )
    output = seed()
    user = User.objects.get(email=STAFF.email)
    assert user.is_superuser
    assert user.check_password("Promoted-Secret-77")
    assert STAFF.password not in output


# --- Refusing to run outside development ----------------------------------------------


def test_refuses_when_settings_do_not_allow_it(settings):
    settings.ALLOW_DEMO_SEED = False
    with pytest.raises(CommandError, match="development only"):
        call_command("seed_demo", stdout=io.StringIO())
    assert not User.objects.exists()
    assert not Product.objects.exists()


def test_refuses_under_production_settings(tmp_path):
    env = {k: v for k, v in os.environ.items() if not k.startswith("DJANGO_")}
    env.update(
        {
            "DJANGO_SETTINGS_MODULE": "config.settings.prod",
            "DJANGO_SECRET_KEY": "test-only-" + "k8Qz2xWv9Lm4Rt7Yp3Nc6Bh1Jd5Gf0Sa" * 2,
            "DJANGO_ALLOWED_HOSTS": "shop.example.edu",
            "DJANGO_SQLITE_PATH": str(tmp_path / "prod.sqlite3"),
        }
    )
    result = subprocess.run(
        [sys.executable, "manage.py", "seed_demo"],
        cwd=settings.BASE_DIR,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode != 0
    assert "development only" in result.stderr
    assert not (tmp_path / "prod.sqlite3").exists()


# --- Stock history ----------------------------------------------------------------


def test_every_demo_products_history_adds_up_to_its_demo_stock():
    for item in DEMO_PRODUCTS:
        assert sum(step.change for step in stock_history_for(item)) == item.stock, item.title


def test_seed_reaches_each_demo_stock_through_recorded_history():
    """Staff history brings each product to its demo stock; demo orders then take a few."""
    output = seed()
    staff = User.objects.get(email=STAFF.email)
    ordered = demo_order_units()
    for item in DEMO_PRODUCTS:
        product = Product.objects.get(title=item.title)
        movements = list(product.stock_movements.exclude(kind__in=ORDER_KINDS).order_by("pk"))
        assert product.stock == item.stock - ordered[item.title], item.title
        assert sum(m.change for m in movements) == item.stock
        assert all(m.user == staff for m in movements)
        if movements:
            assert movements[-1].resulting_stock == item.stock
    expected = sum(len(stock_history_for(item)) for item in DEMO_PRODUCTS)
    assert f"Stock history: {expected} changes recorded" in output


def test_seed_creates_receive_and_adjust_history_with_reasons():
    seed()
    adjustments = StockMovement.objects.filter(kind=MovementKind.ADJUST)
    assert StockMovement.objects.filter(kind=MovementKind.RECEIVE).exists()
    assert adjustments.filter(change__lt=0).exists()
    assert adjustments.filter(change__gt=0).exists()
    assert all(a.reason for a in adjustments)
    goggles = Product.objects.get(title="Lab Safety Goggles")
    assert [(m.kind, m.change) for m in goggles.stock_movements.order_by("pk")] == [
        ("receive", 24),
        ("receive", 8),
        ("adjust", -2),
    ]


def test_rerun_records_no_new_history_and_leaves_stock_alone():
    seed()
    before = StockMovement.objects.count()
    stock = dict(Product.objects.values_list("title", "stock"))

    output = seed()

    assert StockMovement.objects.count() == before
    assert dict(Product.objects.values_list("title", "stock")) == stock
    assert "Stock history: 0 changes recorded" in output


def test_existing_products_get_no_history():
    """A database seeded before Phase 4 keeps its stock exactly as it was."""
    seed()
    hoodie = Product.objects.get(title="Buff Hoodie – Small")
    hoodie_movements = hoodie.stock_movements.count()
    Product.objects.filter(pk=hoodie.pk).update(stock=50)  # e.g. counted by hand

    seed()

    hoodie.refresh_from_db()
    assert hoodie.stock == 50
    assert hoodie.stock_movements.count() == hoodie_movements


# --- Product photos -------------------------------------------------------------


def media_files(settings) -> list:
    root = settings.MEDIA_ROOT
    return sorted(p for p in root.rglob("*") if p.is_file()) if root.exists() else []


def test_every_demo_product_gets_its_photo_with_alt_text(settings):
    output = seed()
    for item in DEMO_PRODUCTS:
        product = Product.objects.get(title=item.title)
        assert product.image, item.title
        assert (settings.MEDIA_ROOT / product.image.name).is_file()
        assert product.image.name.startswith("products/")
        assert product.image.name != f"products/{item.image}"  # stored under a random name
        assert product.alt_text == item.alt_text != product.title
    assert f"Product photos: {len(DEMO_PRODUCTS)} attached" in output


def test_rerun_attaches_no_new_photos(settings):
    seed()
    names = {p.title: p.image.name for p in Product.objects.all()}
    files = media_files(settings)

    output = seed()

    assert {p.title: p.image.name for p in Product.objects.all()} == names
    assert media_files(settings) == files
    assert "Product photos: 0 attached" in output


def test_an_existing_image_is_never_replaced():
    seed()
    hoodie = Product.objects.get(title="Buff Hoodie – Small")
    staff_photo = DEMO_IMAGE_DIR.joinpath("lanyard.jpg").read_bytes()  # any real image
    hoodie.image = File(io.BytesIO(staff_photo), "staff-upload.jpg")
    hoodie.alt_text = "Staff photo of the hoodie"
    hoodie.save()
    uploaded_name = hoodie.image.name

    output = seed()

    hoodie.refresh_from_db()
    assert hoodie.image.name == uploaded_name
    assert hoodie.alt_text == "Staff photo of the hoodie"
    assert "Product photos: 0 attached" in output


def test_a_photo_whose_file_went_missing_is_attached_again(settings):
    seed()
    bottle = Product.objects.get(title="Maroon Water Bottle")
    (settings.MEDIA_ROOT / bottle.image.name).unlink()

    seed()

    bottle.refresh_from_db()
    assert (settings.MEDIA_ROOT / bottle.image.name).is_file()


def test_demo_photos_are_valid_small_and_credited():
    credits = DEMO_IMAGE_DIR.joinpath("CREDITS.md").read_text()
    for name in {item.image for item in DEMO_PRODUCTS}:
        path = DEMO_IMAGE_DIR / name
        with Image.open(path) as photo:
            assert photo.format == "JPEG"
            assert photo.width <= 800
        validate_product_image(File(path.open("rb"), name))  # the upload rules accept it
        assert f"`{name}`" in credits, f"{name} has no credit in CREDITS.md"


# --- Alex's demo cart ----------------------------------------------------------------


def alex_cart_lines():
    from cart.models import CartLine

    return CartLine.objects.filter(cart__user__email=ALEX.email)


def test_seed_fills_alex_cart_with_active_items_and_one_hidden_discontinued_one():
    output = seed()

    lines = alex_cart_lines()
    assert lines.count() == 4
    assert lines.item_count() == 5  # active units, shown as "Cart (5)"
    assert [line.product.title for line in lines.contents().lines] == [
        "Buff Hoodie – Medium",
        "Chemistry Lab Kit",
        "Lab Safety Goggles",
    ]
    assert lines.filter(product__is_active=False).count() == 1
    assert "Cart: 4 lines put in alex@buffshop.test's cart" in output
    # Every active line is within stock.
    assert all(line.quantity <= line.product.stock for line in lines.contents().lines)


def test_seeded_cart_changes_no_stock():
    seed()
    for title in ("Buff Hoodie – Medium", "Chemistry Lab Kit", "Lab Safety Goggles"):
        product = Product.objects.get(title=title)
        assert not StockMovement.objects.filter(product=product, kind=MovementKind.CHECKOUT)
    assert Product.objects.get(title="Buff Hoodie – Medium").stock == 3


def test_rerun_leaves_a_cart_with_items_alone():
    seed()
    lines = alex_cart_lines()
    lines.filter(product__title="Chemistry Lab Kit").delete()
    lines.filter(product__title="Lab Safety Goggles").update(quantity=7)

    output = seed()

    assert lines.count() == 3
    assert lines.get(product__title="Lab Safety Goggles").quantity == 7
    assert "already had items (left unchanged)" in output


def test_rerun_refills_an_emptied_cart():
    seed()
    alex_cart_lines().delete()

    seed()

    assert alex_cart_lines().count() == 4


# --- Demo orders ----------------------------------------------------------------


def demo_orders():
    from orders.models import Order

    return Order.objects.filter(user__email__endswith="@buffshop.test")


def test_seed_places_demo_orders_through_checkout():
    output = seed()

    orders = demo_orders().order_by("order_number")
    assert orders.count() == len(DEMO_ORDERS) == 11
    assert [o.user.email for o in orders] == [demo.email for demo in DEMO_ORDERS]
    for order, demo in zip(orders, DEMO_ORDERS, strict=True):
        assert sorted((line.product_name, line.quantity) for line in order.lines.all()) == sorted(
            demo.items
        )
        # Real checkout: one checkout movement per line, made by the customer.
        checkouts = StockMovement.objects.filter(order=order, kind=MovementKind.CHECKOUT)
        assert checkouts.count() == len(demo.items)
        assert all(m.user == order.user for m in checkouts)
        assert order.order_number in output
        assert order.pickup_code not in output
        assert order.pickup_code_display not in output
    assert "Orders: 11 orders created through checkout:" in output


def test_seed_has_orders_in_every_status_and_both_kinds_of_cancel():
    from orders.models import OrderStatus

    output = seed()

    orders = demo_orders().order_by("order_number")
    assert [order.status for order in orders] == [demo.status for demo in DEMO_ORDERS]
    shown = [order.cancellation_display or order.get_status_display() for order in orders]
    assert shown == [
        # Weeks ago.
        "Picked Up",
        "Picked Up",
        "Cancelled by customer",
        # This week or this month.
        "Picked Up",
        "Picked Up",
        # Now.
        "Placed",
        "Preparing",
        "Ready for Pick Up",
        "Placed",
        f"Cancelled by store: {STORE_CANCEL_REASON}",
        # Collected, then cancelled by the superuser override; Alex sees only
        # the message for customers, never the override's reason.
        f"Cancelled by store: {OVERRIDE_CUSTOMER_MESSAGE}",
    ]
    for order, status in zip(orders, shown, strict=True):
        assert f"  {order.order_number}  {status}" in output
    assert demo_orders().placed().count() == 2  # the dashboard's "Orders (2)"
    assert orders.filter(status=OrderStatus.CANCELLED).count() == 3
    assert OVERRIDE_REASON not in output
    assert set(orders.values_list("status", flat=True)) == set(OrderStatus.values)


DEFAULT_REASONS = {
    "customer": "Cancelled by customer",
    "pickup": "Pickup code checked at handover",
}


def test_every_demo_status_move_is_recorded_by_the_right_person():
    from orders.models import OrderStatusChange

    seed()

    staff = User.objects.get(email=STAFF.email)
    owner = User.objects.get(email=OWNER.email)
    orders = demo_orders().order_by("order_number")
    for order, demo in zip(orders, DEMO_ORDERS, strict=True):
        changes = OrderStatusChange.objects.filter(order=order).order_by("pk")
        assert [(c.new_status, c.reason) for c in changes] == [
            (move.status, move.reason or DEFAULT_REASONS.get(move.by, "")) for move in demo.moves
        ]
        for change, move in zip(changes, demo.moves, strict=True):
            expected = {"customer": order.user, "override": owner}.get(move.by, staff)
            assert change.changed_by == expected
            assert change.is_override is (move.by == "override")


def test_every_demo_cancel_gives_its_stock_back():
    seed()
    for order, demo in zip(demo_orders().order_by("order_number"), DEMO_ORDERS, strict=True):
        restores = StockMovement.objects.filter(order=order, kind=MovementKind.CANCEL)
        expected = sorted(demo.items) if demo.cancelled else []
        assert sorted((m.product.title, m.change) for m in restores) == expected


def test_demo_orders_keep_every_demo_stock_status():
    seed()
    for item in DEMO_PRODUCTS:
        if item.is_active:
            product = Product.objects.get(title=item.title)
            expected = stock_status(item.stock, item.threshold)
            assert product.stock_status == expected, item.title


def test_demo_orders_have_realistic_multi_step_histories():
    """Each history is an unbroken chain from Placed, and some orders have a staff undo."""
    from orders.models import OrderStatus, OrderStatusChange

    seed()

    undone = 0
    for order in demo_orders():
        changes = list(OrderStatusChange.objects.filter(order=order).order_by("pk"))
        current = OrderStatus.PLACED
        for change in changes:
            assert change.old_status == current, order.order_number
            current = change.new_status
        assert current == order.status
        undone += any(c.new_status == OrderStatus.PLACED for c in changes) or any(
            (c.old_status, c.new_status) == (OrderStatus.READY, OrderStatus.PREPARING)
            for c in changes
        )
    assert undone == 2
    assert max(len(demo.moves) for demo in DEMO_ORDERS) >= 3


def test_seed_emails_each_move_into_ready_without_the_code(
    mailoutbox, django_capture_on_commit_callbacks
):
    from orders.models import OrderStatusChange

    with django_capture_on_commit_callbacks(execute=True):
        output = seed()

    into_ready = OrderStatusChange.objects.filter(new_status="ready").select_related("order")
    # Sam's two now (one bounced back to Preparing) and the four handed-over orders.
    assert len(mailoutbox) == into_ready.count() == 7
    assert sorted(email.to[0] for email in mailoutbox) == sorted(
        change.order.user.email for change in into_ready
    )
    for email, change in zip(mailoutbox, into_ready.order_by("pk"), strict=True):
        order = change.order
        assert order.order_number in email.subject
        text = f"{email.subject}\n{email.body}".lower()
        assert order.pickup_code.lower() not in text
        assert order.pickup_code_display.lower() not in text
    assert "Demo data is ready." in output

    with django_capture_on_commit_callbacks(execute=True):
        seed()
    assert len(mailoutbox) == 7  # a rerun moves no orders, so it sends nothing


def test_rerun_places_no_more_orders():
    seed()
    stock = dict(Product.objects.values_list("title", "stock"))

    output = seed()

    assert demo_orders().count() == len(DEMO_ORDERS)
    assert dict(Product.objects.values_list("title", "stock")) == stock
    assert "Orders: none created" in output


def test_a_customer_with_items_in_their_cart_gets_no_demo_orders():
    from accounts.tests.factories import UserFactory
    from cart.models import Cart
    from catalog.tests.factories import ProductFactory

    jordan = UserFactory(email="jordan@buffshop.test")
    keepsake = ProductFactory(title="Keepsake Mug", stock=4)
    Cart.objects.for_user(jordan).add(keepsake, 1)

    seed()

    assert not demo_orders().filter(user=jordan).exists()
    assert demo_orders().filter(user__email="sam@buffshop.test").count() == sum(
        demo.email == "sam@buffshop.test" for demo in DEMO_ORDERS
    )
    assert [(line.product, line.quantity) for line in jordan.cart.lines.all()] == [(keepsake, 1)]
    keepsake.refresh_from_db()
    assert keepsake.stock == 4


def test_a_demo_order_the_stock_cannot_fill_is_skipped_without_changes():
    from catalog.tests.factories import CategoryFactory, ProductFactory

    # Already in the database and sold out, so seeding leaves it at 0.
    ProductFactory(
        title="Maroon Water Bottle", category=CategoryFactory(name="Merchandise"), stock=0
    )

    output = seed()

    # Sam's and Jordan's water bottle orders are skipped; their other orders go through.
    assert demo_orders().filter(user__email="sam@buffshop.test").count() == 3
    assert demo_orders().filter(user__email="jordan@buffshop.test").count() == 3
    assert demo_orders().filter(user__email="alex@buffshop.test").count() == 3
    assert "Orders: 9 orders created" in output
    sam = User.objects.get(email="sam@buffshop.test")
    assert not sam.cart.lines.exists()  # the skipped order took its cart lines back
    assert not StockMovement.objects.filter(product__title="Maroon Water Bottle").exists()


# --- Pickup demo (Phase 10) ------------------------------------------------------


def known_code_order():
    from orders.models import Order

    return Order.objects.get(user__email="sam@buffshop.test", status="ready")


def test_demo_order_is_handed_over_through_pickup_verification():
    from orders.models import OrderStatus, OrderStatusChange

    seed()

    staff = User.objects.get(email=STAFF.email)
    picked_up = demo_orders().filter(status=OrderStatus.PICKED_UP)
    assert sorted(order.user.email for order in picked_up) == [
        "alex@buffshop.test",
        "alex@buffshop.test",
        "jordan@buffshop.test",
        "sam@buffshop.test",
    ]
    for order in picked_up:
        handover = OrderStatusChange.objects.get(order=order, new_status=OrderStatus.PICKED_UP)
        assert (handover.old_status, handover.changed_by, handover.reason) == (
            OrderStatus.READY,
            staff,
            "Pickup code checked at handover",
        )
        # Handover never touches stock: only its checkout movements exist.
        kinds = set(StockMovement.objects.filter(order=order).values_list("kind", flat=True))
        assert kinds == {MovementKind.CHECKOUT}


def test_ready_demo_order_gets_the_documented_code_in_development(settings):
    settings.DEBUG = True  # the test runner turns DEBUG off; the dev server has it on

    output = seed()

    order = known_code_order()
    assert order.pickup_code == "K7F29Q"
    assert f"{order.order_number} uses the documented demo pickup code" in output
    assert "K7F29Q" not in output and "K7F-29Q" not in output
    # Only that order; every other demo order keeps a random code.
    assert demo_orders().filter(pickup_code="K7F29Q").count() == 1

    # Idempotent: a rerun changes no codes and adds no orders.
    codes = dict(demo_orders().values_list("order_number", "pickup_code"))
    seed()
    assert dict(demo_orders().values_list("order_number", "pickup_code")) == codes


@pytest.mark.parametrize(
    "overrides",
    [
        {"DEBUG": False},
        {"ALLOW_DEMO_SEED": False},
        {"DEMO_PICKUP_CODE": None},
        {"DEMO_PICKUP_CODE": "K7F-29O"},  # not a valid code
    ],
    ids=["debug-off", "seed-not-allowed", "no-demo-code", "invalid-demo-code"],
)
def test_known_code_needs_every_safeguard(settings, overrides):
    from demo.seed import demo_pickup_code

    settings.DEBUG = True
    settings.ALLOW_DEMO_SEED = True
    settings.DEMO_PICKUP_CODE = "K7F29Q"
    assert demo_pickup_code() == "K7F29Q"

    for name, value in overrides.items():
        if value is None:
            del settings.DEMO_PICKUP_CODE
        else:
            setattr(settings, name, value)
    assert demo_pickup_code() is None


def test_known_code_is_not_used_when_debug_is_off():
    # The test runner runs with DEBUG off, like production: codes stay random.
    seed()
    assert not demo_orders().filter(pickup_code="K7F29Q").exists()
    assert "uses the documented demo pickup code" not in seed()


def test_known_code_is_never_given_to_a_second_order(settings):
    from orders.tests.factories import OrderFactory

    settings.DEBUG = True
    existing = OrderFactory(pickup_code="K7F29Q")

    output = seed()

    assert known_code_order().pickup_code != "K7F29Q"
    existing.refresh_from_db()
    assert existing.pickup_code == "K7F29Q"
    assert "uses the documented demo pickup code" not in output


# --- Lockout and password-reset demos (Phase 11) ---------------------------------------


def _lock(email):
    client = Client()
    for _ in range(5):
        client.post(reverse("accounts:login"), {"username": email, "password": "wrong-guess"})


def _logs_in(email, password):
    response = Client().post(reverse("accounts:login"), {"username": email, "password": password})
    return response.status_code == 302


def test_seed_names_a_customer_for_the_lockout_and_reset_demos():
    account = next(a for a in DEMO_ACCOUNTS if a.email == LOCKOUT_DEMO_EMAIL)
    assert account.role == "customer"
    assert ALEX.email != LOCKOUT_DEMO_EMAIL  # Alex has the demo cart
    out = seed()
    assert f"Lockout and password-reset demos: use {LOCKOUT_DEMO_EMAIL}" in out
    assert "Login lockouts cleared" not in out  # nothing was locked


def test_rerun_unlocks_the_demo_customer_and_restores_the_demo_password():
    seed()
    account = next(a for a in DEMO_ACCOUNTS if a.email == LOCKOUT_DEMO_EMAIL)
    jordan = User.objects.get(email=LOCKOUT_DEMO_EMAIL)
    jordan.set_password("Changed-During-Demo-26")  # as a reset in the demo would
    jordan.save()
    _lock(LOCKOUT_DEMO_EMAIL)
    assert not _logs_in(LOCKOUT_DEMO_EMAIL, "Changed-During-Demo-26")  # locked

    out = seed()

    assert f"Login lockouts cleared: {LOCKOUT_DEMO_EMAIL}." in out
    assert _logs_in(LOCKOUT_DEMO_EMAIL, account.password)


def test_seed_leaves_other_lockouts_alone():
    _lock("someone.else@buffs.wtamu.edu")
    seed()
    assert AccessAttempt.objects.filter(username="someone.else@buffs.wtamu.edu").exists()


# --- The disabled customer ----------------------------------------------------------


def test_seed_disables_one_customer_with_an_account_history_row():
    out = seed()
    riley = User.objects.get(email=DISABLED_DEMO_EMAIL)
    assert not riley.is_active and not riley.is_staff
    [change] = AccountStatusChange.objects.all()
    assert (change.user, change.action, change.reason, change.changed_by.email) == (
        riley,
        AccountAction.DISABLED,
        DISABLED_DEMO_REASON,
        STAFF.email,
    )
    assert not riley.orders.exists()
    assert f"Disabled-account demo: {DISABLED_DEMO_EMAIL} is disabled" in out
    # Every other demo account is active.
    others = User.objects.filter(email__endswith="@buffshop.test").exclude(pk=riley.pk)
    assert all(user.is_active for user in others)


def test_the_disabled_customer_cannot_log_in():
    seed()
    account = next(a for a in DEMO_ACCOUNTS if a.email == DISABLED_DEMO_EMAIL)
    response = Client().post(
        reverse("accounts:login"), {"username": account.email, "password": account.password}
    )
    assert response.status_code == 200
    assert "The email or password is incorrect. Please try again." in response.content.decode()


def test_rerun_writes_no_more_account_history():
    seed()
    out = seed()
    assert AccountStatusChange.objects.count() == 1
    assert "Account status changes" not in out


def test_rerun_restores_demo_statuses_through_the_account_history():
    seed()
    staff = User.objects.get(email=STAFF.email)
    alex = User.objects.get(email=ALEX.email)
    riley = User.objects.get(email=DISABLED_DEMO_EMAIL)
    order_states = list(Order.objects.values_list("pk", "status"))
    disable_customer(alex, by=staff, reason="Testing during the demo")
    enable_customer(riley, by=staff, reason="Testing during the demo")

    out = seed()

    alex.refresh_from_db()
    riley.refresh_from_db()
    assert alex.is_active and not riley.is_active
    latest = {c.user: c for c in AccountStatusChange.objects.all()[:2]}
    assert (latest[alex].action, latest[alex].reason) == (
        AccountAction.ENABLED,
        REENABLED_DEMO_REASON,
    )
    assert (latest[riley].action, latest[riley].reason) == (
        AccountAction.DISABLED,
        DISABLED_DEMO_REASON,
    )
    assert AccountStatusChange.objects.count() == 5
    assert f"{ALEX.email} enabled again" in out and f"{DISABLED_DEMO_EMAIL} disabled" in out
    # The seed never cancels orders when it disables.
    assert list(Order.objects.values_list("pk", "status")) == order_states


# --- Alert pop-up (Phase 15) ---------------------------------------------------------


def test_after_seeding_the_staff_dashboard_shows_the_alert_pop_up():
    seed()
    client = Client()
    client.force_login(User.objects.get(email=STAFF.email))
    html = client.get(reverse("dashboard:home")).content.decode()
    low = Product.objects.active().low_stock().count()
    assert low > 0
    assert 'data-alert="visible"' in html
    assert ">2 new orders<" in html and f">{low} low stock<" in html


def test_rerun_clears_only_the_demo_staff_alert_state():
    from dashboard.alerts import AlertCounts, SnoozeLength, dismiss, snooze
    from dashboard.models import AlertState

    seed()
    staff = User.objects.get(email=STAFF.email)
    owner = User.objects.get(email=OWNER.email)
    snooze(staff, SnoozeLength.DAY)
    dismiss(owner, AlertCounts(2, 1))

    out = seed()

    assert not AlertState.objects.filter(user=staff).exists()
    assert AlertState.objects.filter(user=owner).exists()
    assert f"Alert pop-up demo: {STAFF.email}'s dismissal and snooze were cleared" in out
    assert "were cleared" not in seed()  # nothing to clear the next time


# --- Analytics demo (Phase 16) ------------------------------------------------------


def seed_at(monkeypatch, moment) -> str:
    """Run the seed as if it were ``moment``."""
    from django.utils import timezone

    monkeypatch.setattr(timezone, "now", lambda: moment)
    return seed()


def chicago(*args):
    from datetime import datetime
    from zoneinfo import ZoneInfo

    return datetime(*args, tzinfo=ZoneInfo("America/Chicago"))


@pytest.mark.parametrize(
    ("moment", "week_orders", "month_orders"),
    [
        # Tuesday 1 December: this week began on Monday 30 November, before this month.
        (chicago(2026, 12, 1, 9), 8, 6),
        # Tuesday 15 December: this month began before this week.
        (chicago(2026, 12, 15, 9), 6, 8),
        # Monday 1 February 2027: both began at the same moment, so they are the same.
        (chicago(2027, 2, 1, 9), 6, 6),
    ],
)
def test_seed_spreads_orders_so_the_periods_differ(monkeypatch, moment, week_orders, month_orders):
    from dashboard.analytics import Period, analytics_for

    seed_at(monkeypatch, moment)

    week, month, everything = (analytics_for(p, moment) for p in Period)
    assert (week.total_orders, month.total_orders, everything.total_orders) == (
        week_orders,
        month_orders,
        11,
    )
    # Collected: two orders weeks ago, two in one period only; Pending: all now.
    assert everything.revenue.collected > max(week.revenue.collected, month.revenue.collected)
    if week_orders != month_orders:
        assert week.revenue.collected != month.revenue.collected
    assert week.revenue.pending == month.revenue.pending == everything.revenue.pending > 0
    # Five different best-sellers over all time, none from cancelled orders.
    assert [(row.product.title, row.units) for row in everything.best_sellers] == [
        ("Buffs Logo T-Shirt – Medium", 8),
        ("Buff Hoodie – Small", 4),
        ("Technical Writing Handbook", 4),
        ("Intro to Business Analytics (3rd ed.)", 3),
        ("Maroon Water Bottle", 1),
    ]


def test_seed_history_is_in_time_order(monkeypatch):
    from orders.models import OrderStatusChange

    seed_at(monkeypatch, chicago(2026, 12, 1, 9))

    orders = list(demo_orders().order_by("order_number"))
    # Order numbers follow the placed dates.
    assert [o.placed_at for o in orders] == sorted(o.placed_at for o in orders)
    for order in orders:
        # Checked out when it was placed; each status move after the last.
        checkouts = StockMovement.objects.filter(order=order, kind=MovementKind.CHECKOUT)
        assert {m.created_at for m in checkouts} == {order.placed_at}
        moments = [order.placed_at] + list(
            OrderStatusChange.objects.filter(order=order)
            .order_by("pk")
            .values_list("changed_at", flat=True)
        )
        assert moments == sorted(moments)
        # A cancel gives the stock back at the moment it is cancelled.
        for restore in StockMovement.objects.filter(order=order, kind=MovementKind.CANCEL):
            assert restore.created_at == moments[-1]
        # The customer joined before ordering.
        assert order.user.date_joined < order.placed_at
    # Every product's stock history adds up in time order, starting from 0.
    for product in Product.objects.all():
        stock = 0
        for movement in product.stock_movements.order_by("created_at", "pk"):
            stock += movement.change
            assert movement.resulting_stock == stock, product.title
        assert stock == product.stock


def test_seeded_orders_keep_the_prices_they_were_placed_at():
    from decimal import Decimal

    seed()
    prices = {item.title: Decimal(item.price) for item in DEMO_PRODUCTS}
    for order in demo_orders():
        for line in order.lines.all():
            assert line.product_name == line.product.title
            assert line.unit_price == prices[line.product_name]
        assert order.total == sum(
            prices[line.product_name] * line.quantity for line in order.lines.all()
        )


def test_backdated_orders_never_go_before_existing_history():
    from django.utils import timezone

    from orders.tests.factories import OrderFactory

    # Someone else's order, placed just now, before the demo orders exist.
    earlier = OrderFactory(placed_at=timezone.now())

    seed()

    # Every demo order is placed at the real time instead, after it, in number order.
    placed = list(demo_orders().order_by("order_number").values_list("placed_at", flat=True))
    assert len(placed) == len(DEMO_ORDERS)
    assert min(placed) >= earlier.placed_at
    assert placed == sorted(placed)


def test_rerun_leaves_every_demo_order_and_its_dates_alone():
    from orders.models import OrderStatusChange

    def snapshot():
        return (
            list(demo_orders().order_by("pk").values_list("order_number", "placed_at", "status")),
            list(OrderStatusChange.objects.order_by("pk").values_list("pk", "changed_at")),
            list(StockMovement.objects.order_by("pk").values_list("pk", "created_at")),
            list(User.objects.order_by("pk").values_list("email", "date_joined")),
        )

    seed()
    before = snapshot()
    seed()
    assert snapshot() == before


def test_demo_order_time_lands_in_the_right_periods_every_day_of_the_year():
    from datetime import timedelta

    from dashboard.analytics import Period, period_range
    from demo.seed import SLOT_ROOM, PlacedWhen, demo_order_time

    for day in range(366):
        now = chicago(2026, 1, 1, 0, 30) + timedelta(days=day, hours=day % 24)
        week, month = period_range(Period.WEEK, now), period_range(Period.MONTH, now)
        assert demo_order_time(PlacedWhen.NOW, now) is None

        weeks_ago = demo_order_time(PlacedWhen.WEEKS_AGO, now)
        assert weeks_ago not in week and weeks_ago not in month

        between = demo_order_time(PlacedWhen.ONE_PERIOD, now)
        assert between <= now - timedelta(hours=12), now
        # The slot's last moment (see test_demo_orders_fit_their_slots) is in the same periods.
        last = between + SLOT_ROOM - timedelta(seconds=1)
        if week.start == month.start:
            assert between not in week and between not in month, now
            assert last not in week and last not in month, now
        else:
            assert (between in week) != (between in month), now
            assert (between in week, between in month) == (last in week, last in month), now


def test_demo_orders_fit_their_slots():
    from collections import defaultdict

    from demo.seed import MOVE_GAP, ORDER_GAP, SLOT_ROOM, PlacedWhen

    # The backdated slots (NOW orders happen at the real time).
    slots = defaultdict(list)
    for demo in DEMO_ORDERS:
        if demo.placed != PlacedWhen.NOW:
            slots[demo.placed].append(demo)
    assert set(slots) == {PlacedWhen.WEEKS_AGO, PlacedWhen.ONE_PERIOD}
    for orders in slots.values():
        # Each order's moves end before the next order in its slot starts...
        assert all(len(demo.moves) * MOVE_GAP < ORDER_GAP for demo in orders)
        # ...and the slot's last move is inside its room.
        assert (len(orders) - 1) * ORDER_GAP + len(orders[-1].moves) * MOVE_GAP < SLOT_ROOM


# --- Superuser override demo (Phase 17) --------------------------------------------


def test_the_override_demo_order_leaves_picked_up_through_a_logged_override():
    from orders.models import OrderStatus, OrderStatusChange

    seed()

    owner = User.objects.get(email=OWNER.email)
    [change] = OrderStatusChange.objects.filter(is_override=True)
    order = change.order
    assert order.user.email == "alex@buffshop.test"
    assert (change.old_status, change.new_status, change.changed_by, change.reason) == (
        OrderStatus.PICKED_UP,
        OrderStatus.CANCELLED,
        owner,
        OVERRIDE_REASON,
    )
    assert order.cancellation_display == f"Cancelled by store: {OVERRIDE_CUSTOMER_MESSAGE}"
    # The handover is still in its history, and the stock came back once.
    assert OrderStatusChange.objects.filter(order=order, new_status=OrderStatus.PICKED_UP).exists()
    restores = StockMovement.objects.filter(order=order, kind=MovementKind.CANCEL)
    assert [(m.product.title, m.change, m.user) for m in restores] == [
        ("Technical Writing Handbook", 1, owner)
    ]
    # A rerun adds no second override.
    seed()
    assert OrderStatusChange.objects.filter(is_override=True).count() == 1


def test_the_override_demo_order_is_skipped_without_an_active_superuser():
    from orders.models import OrderStatusChange

    User.objects.create_user(OWNER.email, "Some-Other-Pass-26", first_name="Not", last_name="Owner")

    output = seed()

    assert not OrderStatusChange.objects.filter(is_override=True).exists()
    assert demo_orders().filter(user__email="alex@buffshop.test").count() == 2
    assert "Orders: 10 orders created" in output
