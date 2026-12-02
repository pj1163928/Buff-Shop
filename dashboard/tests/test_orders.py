"""Staff order management beyond the TDD rules: the list and its filter, the
"Orders (N)" menu count, the order page, advance / undo / cancel, the order's
status history (Phase 9), and the Ready email sent from the advance button."""

import re
from smtplib import SMTPException

import pytest
from django.core.mail.backends.base import BaseEmailBackend
from django.urls import reverse
from django.utils import timezone

from accounts.tests.factories import StaffFactory, UserFactory
from catalog.tests.factories import ProductFactory
from demo.seed import seed_demo
from orders.models import OrderStatus, OrderStatusChange
from orders.services import change_status
from orders.tests.factories import OrderFactory, OrderLineFactory
from orders.transitions import Actor
from stock.models import MovementKind, StockMovement

pytestmark = pytest.mark.django_db

ORDERS = reverse("dashboard:order_list")
S = OrderStatus


@pytest.fixture
def staff(db):
    return StaffFactory(first_name="Casey", last_name="Morgan", is_superuser=False)


@pytest.fixture
def staff_client(client, staff):
    client.force_login(staff)
    return client


def detail_url(order) -> str:
    return reverse("dashboard:order_detail", args=[order.order_number])


def action(client, name, order, seen=None, **data):
    """POST a staff action from a page that showed ``seen`` (default: the order's status)."""
    url = reverse(f"dashboard:order_{name}", args=[order.order_number])
    return client.post(url, {"status": seen or order.status, **data}, follow=True)


def page_messages(response) -> list[str]:
    return [str(m) for m in response.context["messages"]]


def status_of(order) -> str:
    order.refresh_from_db()
    return order.status


def one_of_each_status():
    return {status: OrderFactory(status=status) for status in OrderStatus}


# --- The list and its status filter --------------------------------------------------


def test_order_list_shows_every_order_with_its_details(staff_client):
    customer = UserFactory(first_name="Sam", last_name="Chen")
    order = OrderFactory(user=customer)
    OrderLineFactory(order=order, quantity=2, unit_price="10.00")
    OrderLineFactory(order=order, quantity=1, unit_price="5.50")
    html = staff_client.get(ORDERS).content.decode()
    row = re.search(rf'<tr id="order-{order.order_number}">(.*?)</tr>', html, re.S).group(1)
    assert f'href="{detail_url(order)}"' in row
    assert "Placed" in row and "Sam Chen" in row
    assert re.search(r">\s*3\s*</td>", row)  # units, not lines
    assert "$25.50" in row
    assert order.pickup_code not in html and order.pickup_code_display not in html


@pytest.mark.parametrize("status", list(OrderStatus))
def test_status_filter_shows_only_that_status(staff_client, status):
    orders = one_of_each_status()
    OrderFactory(status=status)  # two in the chosen status
    response = staff_client.get(ORDERS, {"status": status.value})
    shown = list(response.context["orders"])
    assert len(shown) == 2
    assert all(order.status == status for order in shown)
    assert orders[status] in shown


def test_filter_links_show_the_count_for_each_status_and_mark_the_current_one(staff_client):
    one_of_each_status()
    OrderFactory.create_batch(2, status=S.PLACED)
    html = staff_client.get(ORDERS, {"status": "ready"}).content.decode()
    nav = re.search(r'<ul[^>]*id="status-filters">(.*?)</ul>', html, re.S).group(1)
    links = re.findall(r'<a href="([^"]+)"[^>]*?( aria-current="page")?>([^<]+)</a>', nav)
    assert [(href.replace("&amp;", "&"), bool(cur), text) for href, cur, text in links] == [
        (ORDERS, False, "All (7)"),
        (f"{ORDERS}?status=placed", False, "Placed (3)"),
        (f"{ORDERS}?status=preparing", False, "Preparing (1)"),
        (f"{ORDERS}?status=ready", True, "Ready for Pick Up (1)"),
        (f"{ORDERS}?status=picked_up", False, "Picked Up (1)"),
        (f"{ORDERS}?status=cancelled", False, "Cancelled (1)"),
    ]


def test_an_unknown_status_shows_every_order(staff_client):
    one_of_each_status()
    response = staff_client.get(ORDERS, {"status": "lost"})
    assert len(response.context["orders"]) == len(OrderStatus)
    assert response.context["current_status"] is None


def test_order_list_is_newest_first_25_per_page_and_pages_keep_the_filter(staff_client):
    orders = OrderFactory.create_batch(26, status=S.PREPARING)
    OrderFactory(status=S.PLACED)
    first = staff_client.get(ORDERS, {"status": "preparing"})
    assert list(first.context["orders"]) == orders[::-1][:25]
    html = first.content.decode()
    assert "Page 1 of 2" in html
    assert 'href="?status=preparing&amp;page=2"' in html
    second = staff_client.get(ORDERS, {"status": "preparing", "page": 2})
    assert list(second.context["orders"]) == [orders[0]]


def test_empty_lists_say_so(staff_client):
    assert "There are no orders yet." in staff_client.get(ORDERS).content.decode()
    OrderFactory()
    html = staff_client.get(ORDERS, {"status": "ready"}).content.decode()
    assert "There are no orders in Ready for Pick Up." in html


def test_cancelled_orders_say_who_cancelled_them_in_the_list(staff_client, staff):
    OrderFactory(status=S.CANCELLED)
    store = OrderFactory(status=S.PLACED)
    action(staff_client, "cancel", store, reason="Out of print")
    html = staff_client.get(ORDERS).content.decode()
    assert "Cancelled by customer" in html
    assert "Cancelled by store: Out of print" in html


# --- "Orders (N)" in the dashboard menu ------------------------------------------------


def menu_count(html: str) -> str:
    return re.search(r'Orders \(<span id="placed-order-count">(\d+)</span>', html).group(1)


def test_menu_counts_orders_in_placed_only(staff_client):
    one_of_each_status()
    OrderFactory.create_batch(2, status=S.PLACED)
    for url in (reverse("dashboard:home"), ORDERS, reverse("dashboard:product_list")):
        assert menu_count(staff_client.get(url).content.decode()) == "3"


def test_menu_count_follows_status_changes(staff_client):
    order = OrderFactory()
    assert menu_count(staff_client.get(ORDERS).content.decode()) == "1"
    action(staff_client, "advance", order)
    assert menu_count(staff_client.get(ORDERS).content.decode()) == "0"
    action(staff_client, "undo", order, seen=S.PREPARING)
    assert menu_count(staff_client.get(ORDERS).content.decode()) == "1"


def test_menu_marks_orders_as_the_current_section(staff_client):
    order = OrderFactory()
    for url in (ORDERS, detail_url(order)):
        html = staff_client.get(url).content.decode()
        assert re.search(rf'href="{ORDERS}" class="dash-link" aria-current="page"', html)


def test_home_shows_the_new_order_count(staff_client):
    OrderFactory.create_batch(2)
    html = staff_client.get(reverse("dashboard:home")).content.decode()
    assert '<strong id="home-placed-count">2</strong> new orders' in html
    assert f'href="{ORDERS}"' in html


def test_customers_never_get_the_count(client):
    client.force_login(UserFactory())
    response = client.get("/")
    assert "placed_order_count" not in response.context


# --- The order page --------------------------------------------------------------------


def test_order_page_shows_customer_items_total_and_status_but_never_the_code(staff_client):
    customer = UserFactory(first_name="Jordan", last_name="Lee", email="jordan@example.edu")
    order = OrderFactory(user=customer, status=S.PREPARING)
    OrderLineFactory(order=order, product_name="Chemistry Lab Kit", quantity=2, unit_price="65.00")
    html = staff_client.get(detail_url(order)).content.decode()
    assert f"Order {order.order_number}" in html
    assert "Jordan Lee" in html and "jordan@example.edu" in html
    assert "Chemistry Lab Kit" in html
    assert '<td id="order-total" class="px-4 py-3 text-right">$130.00</td>' in html
    assert re.search(r'<span id="order-status">\s*<span class="font-bold">Preparing</span>', html)
    assert order.pickup_code not in html and order.pickup_code_display not in html


def test_unknown_order_is_404_for_staff(staff_client):
    response = staff_client.get(reverse("dashboard:order_detail", args=["BUF-2026-99999"]))
    assert response.status_code == 404


@pytest.mark.parametrize(
    ("status", "advance", "undo", "can_cancel"),
    [
        (S.PLACED, "Mark as Preparing", None, True),
        (S.PREPARING, "Mark as Ready for Pick Up", "Undo: back to Placed", True),
        (S.READY, None, "Undo: back to Preparing", True),
        (S.PICKED_UP, None, None, False),
        (S.CANCELLED, None, None, False),
    ],
)
def test_order_page_offers_only_the_moves_the_table_allows(
    staff_client, status, advance, undo, can_cancel
):
    order = OrderFactory(status=status)
    html = staff_client.get(detail_url(order)).content.decode()
    buttons = re.findall(r'<button type="submit"[^>]*id="(\w+)-button">(.*?)</button>', html, re.S)
    texts = {name: re.sub(r"<[^>]+>|\s+", " ", text).strip() for name, text in buttons}
    assert texts.get("advance") == advance
    assert texts.get("undo") == undo
    assert ("cancel" in texts) is can_cancel
    assert "Picked Up" not in " ".join(texts.values())  # no button ever offers it
    assert ('id="handover-note"' in html) is (status == S.READY)
    assert ('id="closed-note"' in html) is (status in (S.PICKED_UP, S.CANCELLED))


def test_every_action_form_carries_the_status_on_the_page(staff_client):
    order = OrderFactory(status=S.PREPARING)
    html = staff_client.get(detail_url(order)).content.decode()
    forms = re.findall(r'<form method="post" action="/dashboard/[^"]+".*?</form>', html, re.S)
    assert len(forms) == 3
    for form in forms:
        assert '<input type="hidden" name="status" value="preparing">' in form


def test_the_cancel_reason_field_is_labelled_and_says_the_customer_sees_it(staff_client):
    order = OrderFactory()
    html = staff_client.get(detail_url(order)).content.decode()
    assert '<label for="id_reason"' in html
    assert "Reason for cancelling" in html
    assert "The customer sees this on their order" in html


# --- Advance and undo -----------------------------------------------------------------


@pytest.mark.parametrize(
    ("start", "name", "end", "message"),
    [
        (S.PLACED, "advance", S.PREPARING, "is now Preparing."),
        (S.PREPARING, "advance", S.READY, "is now Ready for Pick Up."),
        (S.READY, "undo", S.PREPARING, "is back to Preparing."),
        (S.PREPARING, "undo", S.PLACED, "is back to Placed."),
    ],
)
def test_advance_and_undo_move_one_step_and_write_one_history_row(
    staff_client, staff, start, name, end, message
):
    order = OrderFactory(status=start)
    response = action(staff_client, name, order)
    assert response.redirect_chain[-1][0] == detail_url(order)
    assert status_of(order) == end
    change = OrderStatusChange.objects.get(order=order)
    assert (change.old_status, change.new_status) == (start, end)
    assert change.changed_by == staff
    assert change.reason == ""
    assert page_messages(response) == [f"Order {order.order_number} {message}"]


@pytest.mark.parametrize(
    ("status", "name", "message"),
    [
        (S.READY, "advance", "is Ready for Pick Up. It is handed over only by checking"),
        (S.PICKED_UP, "advance", "is Picked Up, so it can't be changed."),
        (S.CANCELLED, "advance", "is Cancelled, so it can't be changed."),
        (S.PLACED, "undo", "can't do that from Placed."),
        (S.PICKED_UP, "undo", "is Picked Up, so it can't be changed."),
        (S.CANCELLED, "undo", "is Cancelled, so it can't be changed."),
    ],
)
def test_moves_the_table_does_not_allow_are_refused_on_the_server(
    staff_client, status, name, message
):
    order = OrderFactory(status=status)
    response = action(staff_client, name, order)
    assert status_of(order) == status
    assert not OrderStatusChange.objects.exists()
    [shown] = page_messages(response)
    assert message in shown


@pytest.mark.parametrize("seen", ["picked_up", "nonsense", ""])
def test_a_forged_or_missing_status_changes_nothing(staff_client, seen):
    order = OrderFactory(status=S.READY)
    for name in ("advance", "undo", "cancel"):
        response = action(staff_client, name, order, seen=seen or " ", reason="Because")
        assert status_of(order) == S.READY
        assert response.redirect_chain[-1][0] == detail_url(order)
    assert not OrderStatusChange.objects.exists()


def test_a_bad_status_field_says_the_page_was_out_of_date(staff_client):
    order = OrderFactory()
    url = reverse("dashboard:order_advance", args=[order.order_number])
    response = staff_client.post(url, {}, follow=True)
    assert page_messages(response) == [
        "This page was out of date, so nothing was changed. Check the order and try again."
    ]
    assert status_of(order) == S.PLACED


def test_undo_from_a_stale_page_is_refused(staff_client):
    order = OrderFactory(status=S.READY)
    action(staff_client, "undo", order)  # Ready → Preparing
    response = action(staff_client, "undo", order, seen=S.READY)  # a second click
    assert status_of(order) == S.PREPARING
    assert OrderStatusChange.objects.filter(order=order).count() == 1
    assert "has changed since you opened it: it is now Preparing" in page_messages(response)[0]


def test_actions_are_post_only(staff_client):
    order = OrderFactory()
    for name in ("advance", "undo", "cancel"):
        url = reverse(f"dashboard:order_{name}", args=[order.order_number])
        assert staff_client.get(url).status_code == 405


def test_an_action_on_an_unknown_order_is_404(staff_client):
    url = reverse("dashboard:order_advance", args=["BUF-2026-99999"])
    assert staff_client.post(url, {"status": "placed"}).status_code == 404


# --- Cancel ---------------------------------------------------------------------------


@pytest.mark.parametrize("start", [S.PLACED, S.PREPARING, S.READY])
def test_staff_cancel_works_before_pickup_and_restores_stock(staff_client, staff, start):
    hoodie = ProductFactory(stock=3)
    kit = ProductFactory(stock=0, is_active=False)  # discontinued since: still restored
    order = OrderFactory(status=start)
    OrderLineFactory(order=order, product=hoodie, quantity=2)
    OrderLineFactory(order=order, product=kit, quantity=1)

    response = action(staff_client, "cancel", order, reason="  Damaged in storage  ")

    order.refresh_from_db()
    hoodie.refresh_from_db()
    kit.refresh_from_db()
    assert order.status == S.CANCELLED
    assert order.cancellation_display == "Cancelled by store: Damaged in storage"
    assert (hoodie.stock, kit.stock) == (5, 1)
    restores = StockMovement.objects.filter(order=order, kind=MovementKind.CANCEL)
    assert sorted((m.product.pk, m.change, m.user_id) for m in restores) == sorted(
        [(hoodie.pk, 2, staff.pk), (kit.pk, 1, staff.pk)]
    )
    change = OrderStatusChange.objects.get(order=order)
    assert (change.old_status, change.new_status) == (start, S.CANCELLED)
    assert (change.changed_by, change.reason) == (staff, "Damaged in storage")
    assert page_messages(response) == [
        f"Order {order.order_number} is cancelled and its stock is back on the shelf. "
        "The customer sees “Cancelled by store: Damaged in storage”."
    ]


def test_staff_cancel_is_refused_once_the_order_is_picked_up(staff_client):
    product = ProductFactory(stock=4)
    order = OrderFactory(status=S.PICKED_UP)
    OrderLineFactory(order=order, product=product, quantity=2)
    response = action(staff_client, "cancel", order, reason="Customer changed their mind")
    product.refresh_from_db()
    assert status_of(order) == S.PICKED_UP
    assert product.stock == 4
    assert not StockMovement.objects.exists()
    assert not OrderStatusChange.objects.exists()
    assert page_messages(response) == [
        f"Order {order.order_number} has been picked up, so it can't be cancelled."
    ]


def test_cancelling_an_already_cancelled_order_changes_nothing(staff_client):
    order = OrderFactory(status=S.CANCELLED)
    response = action(staff_client, "cancel", order, reason="Again")
    order.refresh_from_db()
    assert order.cancellation_display == "Cancelled by customer"
    assert page_messages(response) == [f"Order {order.order_number} is already cancelled."]


def test_a_cancel_after_the_customer_cancelled_is_stale_and_restores_nothing(staff_client):
    product = ProductFactory(stock=1)
    order = OrderFactory(status=S.CANCELLED)  # cancelled by the customer meanwhile
    OrderLineFactory(order=order, product=product, quantity=2)
    response = action(staff_client, "cancel", order, seen=S.PLACED, reason="Out of print")
    product.refresh_from_db()
    assert product.stock == 1
    assert not StockMovement.objects.exists()
    assert "has changed since you opened it: it is now Cancelled" in page_messages(response)[0]


def test_a_reason_over_200_characters_is_refused_with_a_message(staff_client):
    order = OrderFactory()
    url = reverse("dashboard:order_cancel", args=[order.order_number])
    response = staff_client.post(url, {"status": "placed", "reason": "x" * 201})
    assert response.status_code == 200
    assert "at most 200 characters" in response.content.decode()
    assert status_of(order) == S.PLACED


def test_a_refused_cancel_keeps_what_was_typed_and_links_the_error(staff_client):
    order = OrderFactory()
    url = reverse("dashboard:order_cancel", args=[order.order_number])
    html = staff_client.post(url, {"status": "placed", "reason": "x" * 201}).content.decode()
    assert "x" * 201 in html  # not lost
    assert 'aria-invalid="true"' in html
    assert 'id="id_reason_error"' in html
    assert 'role="alert"' in html


def test_customer_sees_the_store_reason_in_their_order_list_and_page(client, staff):
    customer = UserFactory()
    order = OrderFactory(user=customer)
    client.force_login(staff)
    action(client, "cancel", order, reason="Out of print")
    client.force_login(customer)
    for url in (reverse("orders:list"), reverse("orders:detail", args=[order.order_number])):
        assert "Cancelled by store: Out of print" in client.get(url).content.decode()


# --- Status history (Phase 9) -----------------------------------------------------------


def history_rows(html: str) -> list[str]:
    """The status history table's rows, top to bottom, as a screen reader reads them
    (plain text, without the ``aria-hidden`` arrows and dashes)."""
    table = re.search(r'<table[^>]*id="status-history".*?<tbody[^>]*>(.*?)</tbody>', html, re.S)
    rows = re.findall(r"<tr[^>]*>(.*?)</tr>", table.group(1), re.S)
    rows = [re.sub(r'<span aria-hidden="true">.*?</span>', " ", row) for row in rows]
    return [" ".join(re.sub(r"<[^>]+>", " ", row).split()) for row in rows]


def test_order_page_lists_every_status_change_newest_first(staff_client, staff):
    customer = UserFactory(first_name="Sam", last_name="Chen")
    order = OrderFactory(user=customer)
    OrderLineFactory(order=order)
    for name in ("advance", "advance", "undo", "advance"):
        action(staff_client, name, order)
        order.refresh_from_db()
    action(staff_client, "cancel", order, reason="Damaged in the stockroom")

    html = staff_client.get(detail_url(order)).content.decode()
    rows = history_rows(html)
    assert len(rows) == 6  # five changes, then "Placed"
    changes = [
        "Ready for Pick Up to Cancelled",
        "Preparing to Ready for Pick Up",
        "Ready for Pick Up to Preparing",
        "Preparing to Ready for Pick Up",
        "Placed to Preparing",
    ]
    for row, change in zip(rows, changes, strict=False):
        assert change in row
        assert "Casey Morgan (staff)" in row
    assert "Damaged in the stockroom" in rows[0]
    assert "No reason given" in rows[1]
    assert "Placed" in rows[-1] and "Sam Chen (customer)" in rows[-1]
    assert "Order placed at checkout" in rows[-1]


def test_history_shows_the_time_of_each_change(staff_client):
    order = OrderFactory()
    action(staff_client, "advance", order)
    change = OrderStatusChange.objects.get(order=order)
    html = staff_client.get(detail_url(order)).content.decode()
    row = re.search(rf'<tr id="status-change-{change.pk}">(.*?)</tr>', html, re.S).group(1)
    local = timezone.localtime(change.changed_at)
    assert f'<time datetime="{local.isoformat()}">' in row
    assert local.strftime("%b %-d, %Y") in row


def test_history_shows_a_customer_cancel_by_the_customer(staff_client):
    customer = UserFactory(first_name="Jordan", last_name="Lee")
    order = OrderFactory(user=customer)
    change_status(order, S.CANCELLED, actor=Actor.CUSTOMER, user=customer)
    rows = history_rows(staff_client.get(detail_url(order)).content.decode())
    assert "Placed to Cancelled" in rows[0]
    assert "Jordan Lee (customer)" in rows[0]
    assert "Cancelled by customer" in rows[0]


def test_a_new_order_shows_only_placed_in_its_history(staff_client):
    order = OrderFactory()
    rows = history_rows(staff_client.get(detail_url(order)).content.decode())
    assert len(rows) == 1 and "Placed" in rows[0]


def test_history_is_shown_with_a_refused_cancel_too(staff_client):
    order = OrderFactory()
    url = reverse("dashboard:order_cancel", args=[order.order_number])
    html = staff_client.post(url, {"status": "placed", "reason": ""}).content.decode()
    assert 'id="status-history"' in html


def test_history_is_a_labelled_scrollable_table(staff_client):
    html = staff_client.get(detail_url(OrderFactory())).content.decode()
    assert re.search(r'role="region" aria-labelledby="history-caption" tabindex="0"', html)
    assert "Status history for order" in html
    for heading in ("When", "Change", "By", "Reason"):
        assert f'<th scope="col" class="px-4 py-3">{heading}</th>' in html


# --- The Ready email from the advance button (Phase 9) ---------------------------------


def test_marking_an_order_ready_emails_the_customer(
    staff_client, mailoutbox, django_capture_on_commit_callbacks
):
    customer = UserFactory(email="sam@example.edu")
    order = OrderFactory(user=customer, status=S.PREPARING)
    OrderLineFactory(order=order)
    with django_capture_on_commit_callbacks(execute=True):
        action(staff_client, "advance", order)
    assert status_of(order) == S.READY
    assert [email.to for email in mailoutbox] == [["sam@example.edu"]]
    assert order.order_number in mailoutbox[0].subject


@pytest.mark.parametrize(("start", "name"), [(S.PLACED, "advance"), (S.READY, "undo")])
def test_other_buttons_send_no_email(
    staff_client, mailoutbox, django_capture_on_commit_callbacks, start, name
):
    order = OrderFactory(status=start)
    with django_capture_on_commit_callbacks(execute=True):
        action(staff_client, name, order)
        action(staff_client, "cancel", OrderFactory(status=S.READY), reason="Recalled")
    assert mailoutbox == []


class DownMailBackend(BaseEmailBackend):
    def send_messages(self, email_messages):
        raise SMTPException("Mail server unavailable")


def test_a_mail_failure_shows_staff_no_error_page(
    staff_client, settings, caplog, django_capture_on_commit_callbacks
):
    settings.MAILERS = {"default": {"BACKEND": f"{__name__}.DownMailBackend"}}
    order = OrderFactory(status=S.PREPARING)
    OrderLineFactory(order=order)
    with django_capture_on_commit_callbacks(execute=True):
        response = action(staff_client, "advance", order)
    assert response.status_code == 200
    assert response.redirect_chain == [(detail_url(order), 302)]
    assert page_messages(response) == [f"Order {order} is now Ready for Pick Up."]
    assert status_of(order) == S.READY
    assert f"Couldn't send the Ready for Pick Up email for order {order}." in caplog.text
    assert order.pickup_code not in caplog.text


# --- With the demo data ----------------------------------------------------------------


def test_seeded_demo_data_fills_every_filter(staff_client):
    seed_demo()
    html = staff_client.get(ORDERS).content.decode()
    assert menu_count(html) == "2"
    for label in ("All (11)", "Placed (2)", "Preparing (1)", "Ready for Pick Up (1)"):
        assert label in html
    assert "Cancelled (3)" in html  # one by the superuser override demo (Phase 17)
    assert "Picked Up (4)" in html  # handed over through pickup verification (Phase 10)
