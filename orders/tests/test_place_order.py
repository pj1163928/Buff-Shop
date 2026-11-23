"""Checkout through ``place_order()``: success, snapshots, numbering and refusals."""

import uuid
from datetime import UTC, datetime
from decimal import Decimal

import pytest
from django.db import IntegrityError

from accounts.tests.factories import UserFactory
from cart.models import CartLine
from cart.tests.factories import CartFactory, CartLineFactory
from catalog.tests.factories import ProductFactory
from orders import codes, services
from orders.models import Order, OrderNumberSequence, OrderStatus
from orders.services import (
    CheckoutRefused,
    EmptyCart,
    StaleSubmission,
    place_order,
)
from orders.tests.factories import OrderFactory
from stock.models import MovementKind, StockMovement

pytestmark = pytest.mark.django_db


def cart_with(customer, *items):
    """Fill ``customer``'s cart with (product, quantity) pairs."""
    cart = CartFactory(user=customer)
    for product, quantity in items:
        CartLineFactory(cart=cart, product=product, quantity=quantity)
    return cart


def place(customer, token=None):
    return place_order(customer, submission_token=token or uuid.uuid4())


def test_successful_checkout_deducts_stock_with_one_checkout_movement_per_line():
    customer = UserFactory()
    hoodie = ProductFactory(title="Hoodie", stock=5)
    kit = ProductFactory(title="Kit", stock=2)
    cart_with(customer, (hoodie, 2), (kit, 2))

    placed = place(customer)

    assert placed.created
    order = placed.order
    hoodie.refresh_from_db()
    kit.refresh_from_db()
    assert (hoodie.stock, kit.stock) == (3, 0)  # the last units can be ordered
    movements = StockMovement.objects.order_by("product__title")
    assert [(m.product, m.change, m.kind, m.order, m.user) for m in movements] == [
        (hoodie, -2, MovementKind.CHECKOUT, order, customer),
        (kit, -2, MovementKind.CHECKOUT, order, customer),
    ]


def test_successful_checkout_empties_the_cart():
    customer = UserFactory()
    cart = cart_with(customer, (ProductFactory(), 1), (ProductFactory(), 3))

    place(customer)

    assert not CartLine.objects.filter(cart=cart).exists()


def test_hidden_line_for_a_discontinued_product_is_not_ordered_and_stays_hidden():
    customer = UserFactory()
    live = ProductFactory(title="Live", stock=4)
    gone = ProductFactory(title="Gone", stock=4, is_active=False)
    cart = cart_with(customer, (live, 1), (gone, 2))

    order = place(customer).order

    assert [line.product for line in order.lines.all()] == [live]
    gone.refresh_from_db()
    assert gone.stock == 4
    assert list(CartLine.objects.filter(cart=cart).values_list("product", "quantity")) == [
        (gone.pk, 2)
    ]


def test_order_is_placed_for_the_customer_with_a_well_formed_number_and_code():
    customer = UserFactory()
    cart_with(customer, (ProductFactory(), 1))

    order = place(customer).order

    assert order.user == customer
    assert order.status == OrderStatus.PLACED
    assert order.order_number.startswith("BUF-")
    assert len(order.pickup_code) == 6
    assert set(order.pickup_code) <= set(codes.PICKUP_CODE_ALPHABET)


def test_order_lines_snapshot_name_and_price():
    customer = UserFactory()
    hoodie = ProductFactory(title="Buff Hoodie – Medium", price=Decimal("44.99"))
    cart_with(customer, (hoodie, 2))

    order = place(customer).order

    line = order.lines.get()
    assert (line.product_name, line.unit_price, line.quantity) == (
        "Buff Hoodie – Medium",
        Decimal("44.99"),
        2,
    )
    assert line.line_total == Decimal("89.98")
    assert order.total == Decimal("89.98")


def test_changing_a_product_after_ordering_does_not_change_the_order():
    customer = UserFactory()
    hoodie = ProductFactory(title="Hoodie", price=Decimal("40.00"))
    kit = ProductFactory(title="Kit", price=Decimal("5.50"))
    cart_with(customer, (hoodie, 2), (kit, 1))
    order = place(customer).order

    hoodie.price = Decimal("99.00")
    hoodie.title = "Hoodie (renamed)"
    hoodie.save()

    order = Order.objects.get(pk=order.pk)
    assert order.total == Decimal("85.50")
    assert [line.product_name for line in order.lines.all()] == ["Hoodie", "Kit"]


def test_order_numbers_count_up_within_a_year():
    numbers = []
    for _ in range(3):
        customer = UserFactory()
        cart_with(customer, (ProductFactory(), 1))
        numbers.append(place(customer).order.order_number)

    year = numbers[0][4:8]
    assert numbers == [f"BUF-{year}-00001", f"BUF-{year}-00002", f"BUF-{year}-00003"]


def test_order_numbers_restart_each_year_using_the_shop_time_zone(settings, monkeypatch):
    settings.TIME_ZONE = "America/Chicago"
    OrderNumberSequence.objects.create(year=2026, last_number=41)
    customer = UserFactory()
    cart_with(customer, (ProductFactory(), 1))
    # 03:00 UTC on 1 January 2027 is still 31 December 2026 in Texas.
    monkeypatch.setattr(services.timezone, "now", lambda: datetime(2027, 1, 1, 3, 0, tzinfo=UTC))
    assert place(customer).order.order_number == "BUF-2026-00042"

    cart_with(other := UserFactory(), (ProductFactory(), 1))
    monkeypatch.setattr(services.timezone, "now", lambda: datetime(2027, 1, 1, 7, 0, tzinfo=UTC))
    assert place(other).order.order_number == "BUF-2027-00001"


def test_refused_checkout_gives_its_order_number_back():
    customer = UserFactory()
    cart = cart_with(customer, (ProductFactory(stock=0), 1))
    with pytest.raises(CheckoutRefused):
        place(customer)

    cart.lines.all().delete()
    CartLineFactory(cart=cart, product=ProductFactory(stock=3), quantity=1)
    assert place(customer).order.order_number.endswith("-00001")


def test_short_items_are_reported_with_what_was_asked_and_what_is_left():
    customer = UserFactory()
    short = ProductFactory(title="Short", stock=1)
    none_left = ProductFactory(title="None left", stock=0)
    cart_with(customer, (short, 3), (none_left, 2), (ProductFactory(title="Fine"), 1))

    with pytest.raises(CheckoutRefused) as refused:
        place(customer)

    items = refused.value.short_items
    assert [(i.product, i.requested, i.available) for i in items] == [
        (none_left, 2, 0),
        (short, 3, 1),
    ]
    assert [i.message for i in items] == [
        "None left is out of stock.",
        "Short: you asked for 3, only 1 left.",
    ]
    assert not Order.objects.exists()
    assert not OrderNumberSequence.objects.filter(last_number__gt=0).exists()


@pytest.mark.parametrize("inactive_only", [False, True])
def test_empty_cart_is_refused(inactive_only):
    customer = UserFactory()
    if inactive_only:  # only a hidden line, which the customer can't see or order
        cart_with(customer, (ProductFactory(is_active=False), 1))

    with pytest.raises(EmptyCart):
        place(customer)
    assert not Order.objects.exists()


def test_repeated_token_returns_the_same_order_even_after_the_cart_is_refilled():
    customer = UserFactory()
    hoodie = ProductFactory(stock=10)
    cart = cart_with(customer, (hoodie, 2))
    token = uuid.uuid4()
    first = place(customer, token)

    CartLineFactory(cart=cart, product=hoodie, quantity=4)  # refilled in another tab
    again = place(customer, token)

    assert again.order == first.order
    assert not again.created
    assert Order.objects.count() == 1
    hoodie.refresh_from_db()
    assert hoodie.stock == 8
    assert CartLine.objects.get(cart=cart).quantity == 4  # the new cart is left alone


def test_a_token_from_another_users_order_is_refused():
    token = uuid.uuid4()
    owner = UserFactory()
    cart_with(owner, (ProductFactory(), 1))
    place(owner, token)
    intruder = UserFactory()
    cart_with(intruder, (ProductFactory(), 1))

    with pytest.raises(StaleSubmission):
        place(intruder, token)
    assert Order.objects.count() == 1
    assert CartLine.objects.filter(cart__user=intruder).exists()


def test_checkout_gives_up_if_every_drawn_code_is_taken(monkeypatch):
    OrderFactory(pickup_code="AAAAAA")
    monkeypatch.setattr(codes, "new_pickup_code", lambda: "AAAAAA")
    customer = UserFactory()
    product = ProductFactory(stock=3)
    cart_with(customer, (product, 1))

    with pytest.raises(RuntimeError, match="No unused pickup code"):
        place(customer)
    product.refresh_from_db()
    assert product.stock == 3
    assert Order.objects.count() == 1


@pytest.mark.parametrize("field", ["pickup_code", "order_number", "submission_token"])
def test_database_refuses_a_duplicate_pickup_code_order_number_or_token(field):
    first = OrderFactory()
    with pytest.raises(IntegrityError):
        OrderFactory(**{field: getattr(first, field)})
