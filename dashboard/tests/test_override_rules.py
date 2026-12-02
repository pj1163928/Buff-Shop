"""The three Phase 17 TDD rules for the superuser status override.

1. Only the superuser can override, and a reason is required.
2. Nothing leaves Cancelled.
3. Overriding into Cancelled restores stock exactly once.
"""

import pytest
from django.urls import reverse

from accounts.tests.factories import StaffFactory, SuperuserFactory
from catalog.tests.factories import ProductFactory
from orders.models import CancellationSource, Order, OrderStatus, OrderStatusChange
from orders.services import StaleStatus, TransitionRefused, change_status
from orders.tests.factories import OrderFactory, OrderLineFactory
from orders.transitions import Actor
from stock.models import MovementKind, StockMovement

pytestmark = pytest.mark.django_db

REASON_REQUIRED = "Enter a reason for the override. It is kept in the history."


def test_override_requires_superuser_and_reason(client):
    product = ProductFactory(stock=5)
    order = OrderFactory(status=OrderStatus.READY)
    OrderLineFactory(order=order, product=product, quantity=2)
    override = reverse("dashboard:order_override", args=[order.order_number])
    post = {"status": OrderStatus.READY, "new_status": OrderStatus.PLACED}

    # Plain staff are refused outright.
    client.force_login(StaffFactory())
    response = client.post(override, post | {"reason": "Staff trying"})
    assert response.status_code == 403

    # The superuser without a reason (empty or blank) is refused.
    owner = SuperuserFactory()
    client.force_login(owner)
    for blank in ("", "   "):
        response = client.post(override, post | {"reason": blank})
        assert response.status_code == 200
        assert REASON_REQUIRED in response.content.decode()

    order.refresh_from_db()
    assert order.status == OrderStatus.READY
    assert not OrderStatusChange.objects.filter(order=order).exists()

    # With a reason, the status changes, and one history row is marked as an override.
    response = client.post(override, post | {"reason": "Marked ready by mistake"})
    assert response.status_code == 302
    order.refresh_from_db()
    assert order.status == OrderStatus.PLACED
    change = OrderStatusChange.objects.get(order=order)
    assert change.is_override is True
    assert (change.old_status, change.new_status) == (OrderStatus.READY, OrderStatus.PLACED)
    assert change.reason == "Marked ready by mistake"
    assert change.changed_by == owner
    product.refresh_from_db()
    assert product.stock == 5  # only a cancel moves stock


@pytest.mark.parametrize("target", [s for s in OrderStatus if s != OrderStatus.CANCELLED])
def test_override_cannot_leave_cancelled(target):
    product = ProductFactory(stock=5)
    order = OrderFactory(status=OrderStatus.CANCELLED)  # cancelled by the customer
    OrderLineFactory(order=order, product=product, quantity=2)

    with pytest.raises(TransitionRefused):
        change_status(
            order,
            target,
            actor=Actor.OVERRIDE,
            user=SuperuserFactory(),
            reason="Customer changed their mind again",
        )

    order.refresh_from_db()
    product.refresh_from_db()
    assert order.status == OrderStatus.CANCELLED
    assert order.cancellation_source == CancellationSource.CUSTOMER
    assert product.stock == 5
    assert not OrderStatusChange.objects.filter(order=order).exists()
    assert not StockMovement.objects.filter(order=order).exists()


def test_override_into_cancelled_restores_stock_once():
    product = ProductFactory(stock=5)
    order = OrderFactory(status=OrderStatus.PICKED_UP)
    OrderLineFactory(order=order, product=product, quantity=2)
    owner = SuperuserFactory()
    # A second copy, as loaded by a second click or tab before the first override.
    second_click = Order.objects.get(pk=order.pk)

    change_status(
        order,
        OrderStatus.CANCELLED,
        actor=Actor.OVERRIDE,
        user=owner,
        reason="Returned unopened the same day",
    )

    product.refresh_from_db()
    assert product.stock == 7
    restores = StockMovement.objects.filter(order=order, kind=MovementKind.CANCEL)
    assert [(m.product, m.change, m.user) for m in restores] == [(product, 2, owner)]

    # The second attempt is refused, and the stock doesn't rise again.
    with pytest.raises(StaleStatus):
        change_status(
            second_click,
            OrderStatus.CANCELLED,
            actor=Actor.OVERRIDE,
            user=owner,
            reason="Returned unopened the same day",
        )
    # Nor can anyone override the cancelled order into Cancelled again.
    with pytest.raises(TransitionRefused):
        change_status(
            Order.objects.get(pk=order.pk),
            OrderStatus.CANCELLED,
            actor=Actor.OVERRIDE,
            user=owner,
            reason="Again",
        )

    product.refresh_from_db()
    assert product.stock == 7
    assert StockMovement.objects.filter(order=order, kind=MovementKind.CANCEL).count() == 1
    assert OrderStatusChange.objects.filter(order=order).count() == 1
