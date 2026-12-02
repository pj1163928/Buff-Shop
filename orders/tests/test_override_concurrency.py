"""The superuser override on real SQLite, from separate threads and connections (Phase 17).

Like ``test_pickup_concurrency.py``: each thread has its own database
connection and a barrier releases them at once. It checks that the override's
IMMEDIATE transaction and conditional UPDATE (not ``select_for_update()``,
which SQLite ignores) let only one of several simultaneous overrides succeed,
so stock is restored once.
"""

import pytest

from accounts.tests.factories import SuperuserFactory
from catalog.models import Product
from catalog.tests.factories import ProductFactory
from orders.models import Order, OrderStatus, OrderStatusChange
from orders.services import StaleStatus, TransitionRefused, change_status
from orders.tests.factories import OrderFactory, OrderLineFactory
from orders.tests.test_pickup_concurrency import race
from orders.transitions import Actor
from stock.models import MovementKind, StockMovement

# Real commits are needed so each thread's connection sees the others' writes.
pytestmark = pytest.mark.django_db(transaction=True)


def override_to(order_pk, owner, target):
    def call() -> str:
        # Each "click" loaded the order before any of them acted.
        order = Order.objects.get(pk=order_pk)
        order.status = OrderStatus.PICKED_UP
        try:
            change_status(
                order, target, actor=Actor.OVERRIDE, user=owner, reason="Returned unopened"
            )
        except StaleStatus:
            return "stale"
        except TransitionRefused:
            return "refused"
        return "overridden"

    return call


def test_simultaneous_override_cancels_restore_stock_once():
    product = ProductFactory(stock=5)
    order = OrderFactory(status=OrderStatus.PICKED_UP)
    OrderLineFactory(order=order, product=product, quantity=2)
    owner = SuperuserFactory()

    outcomes = race([override_to(order.pk, owner, OrderStatus.CANCELLED) for _ in range(4)])

    assert outcomes == ["overridden", "stale", "stale", "stale"]
    assert Order.objects.get(pk=order.pk).status == OrderStatus.CANCELLED
    assert Product.objects.get(pk=product.pk).stock == 7
    assert StockMovement.objects.filter(order=order, kind=MovementKind.CANCEL).count() == 1
    assert OrderStatusChange.objects.filter(order=order).count() == 1


def test_simultaneous_overrides_to_different_statuses_make_one_change():
    product = ProductFactory(stock=5)
    order = OrderFactory(status=OrderStatus.PICKED_UP)
    OrderLineFactory(order=order, product=product, quantity=2)
    owner = SuperuserFactory()

    outcomes = race(
        [
            override_to(order.pk, owner, OrderStatus.CANCELLED),
            override_to(order.pk, owner, OrderStatus.READY),
        ]
    )

    assert outcomes == ["overridden", "stale"]
    final = Order.objects.get(pk=order.pk).status
    assert OrderStatusChange.objects.filter(order=order).count() == 1
    # Stock is back only if the cancel was the one that won.
    restored = final == OrderStatus.CANCELLED
    assert Product.objects.get(pk=product.pk).stock == (7 if restored else 5)
