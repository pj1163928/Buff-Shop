"""The three checkout rules built test-first (Phase 6 TDD)."""

import uuid

import pytest
from django.db import IntegrityError
from django.urls import reverse

from accounts.tests.factories import UserFactory
from cart.models import CartLine
from cart.tests.factories import CartFactory, CartLineFactory
from catalog.models import Product
from catalog.tests.factories import ProductFactory
from orders import codes
from orders.codes import PICKUP_CODE_ALPHABET
from orders.models import Order
from orders.services import place_order
from orders.tests.factories import OrderFactory
from stock.models import StockMovement

pytestmark = pytest.mark.django_db


def test_checkout_with_short_items_changes_nothing(client):
    """All or nothing: one short item stops the whole order, and every short item is named."""
    customer = UserFactory()
    enough = ProductFactory(title="Alpha Lab Coat", stock=5)
    short = ProductFactory(title="Beta Hoodie", stock=1)
    sold_out = ProductFactory(title="Gamma Goggles", stock=0)
    cart = CartFactory(user=customer)
    for product, quantity in ((enough, 2), (short, 3), (sold_out, 1)):
        CartLineFactory(cart=cart, product=product, quantity=quantity)
    client.force_login(customer)

    response = client.post(reverse("orders:place"), {"token": uuid.uuid4()})

    assert response.status_code == 200
    assert not Order.objects.exists()
    assert dict(Product.objects.values_list("title", "stock")) == {
        "Alpha Lab Coat": 5,
        "Beta Hoodie": 1,
        "Gamma Goggles": 0,
    }
    assert not StockMovement.objects.exists()
    assert sorted(CartLine.objects.filter(cart=cart).values_list("product__title", "quantity")) == [
        ("Alpha Lab Coat", 2),
        ("Beta Hoodie", 3),
        ("Gamma Goggles", 1),
    ]
    html = response.content.decode()
    assert "Beta Hoodie: you asked for 3, only 1 left." in html
    assert "Gamma Goggles is out of stock." in html
    assert "Alpha Lab Coat:" not in html  # the item with enough stock isn't listed as short


def test_repeated_submission_creates_one_order(client):
    """A double click (or the browser resending the form) makes one order, deducted once."""
    customer = UserFactory()
    hoodie = ProductFactory(title="Buff Hoodie", stock=5)
    CartLineFactory(cart=CartFactory(user=customer), product=hoodie, quantity=2)
    client.force_login(customer)
    submission = {"token": uuid.uuid4()}

    first = client.post(reverse("orders:place"), submission)
    second = client.post(reverse("orders:place"), submission)

    order = Order.objects.get()
    confirmation = reverse("orders:detail", args=[order.order_number])
    assert first.status_code == 302 and first.url == confirmation
    assert second.status_code == 302 and second.url == confirmation
    hoodie.refresh_from_db()
    assert hoodie.stock == 3
    assert StockMovement.objects.filter(product=hoodie).count() == 1


def test_pickup_code_retries_on_collision(monkeypatch):
    """A new code that matches an existing order's is thrown away and a fresh one drawn."""
    existing = OrderFactory(pickup_code="K7F29Q")
    customer = UserFactory()
    CartLineFactory(cart=CartFactory(user=customer), quantity=1)
    real_source = codes.new_pickup_code
    draws = []

    def collides_first() -> str:
        draws.append(1)
        return existing.pickup_code if len(draws) == 1 else real_source()

    monkeypatch.setattr(codes, "new_pickup_code", collides_first)

    try:
        order = place_order(customer, submission_token=uuid.uuid4()).order
    except IntegrityError as crash:
        pytest.fail(f"Checkout crashed instead of drawing a new code: {crash}")

    assert len(draws) == 2  # the colliding code was rejected, then one fresh draw
    assert order.pickup_code != existing.pickup_code
    assert len(order.pickup_code) == 6
    assert set(order.pickup_code) <= set(PICKUP_CODE_ALPHABET)
    assert not set(order.pickup_code) & set("0O1I")
    assert Order.objects.count() == 2
