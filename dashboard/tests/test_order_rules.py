"""The two Phase 8 TDD rules for staff order management.

1. Staff cancel needs a reason, which the customer then sees.
2. A stale status change is refused, so a double click can't skip a status.
"""

import pytest
from django.test import Client
from django.urls import reverse

from accounts.tests.factories import StaffFactory, UserFactory
from catalog.tests.factories import ProductFactory
from orders.models import OrderStatus, OrderStatusChange
from orders.tests.factories import OrderFactory, OrderLineFactory
from stock.models import MovementKind, StockMovement

pytestmark = pytest.mark.django_db

REASON_REQUIRED = "Enter a reason for cancelling. The customer will see it."


def test_staff_cancel_requires_reason(client):
    customer = UserFactory()
    product = ProductFactory(stock=5)
    order = OrderFactory(user=customer, status=OrderStatus.PREPARING)
    OrderLineFactory(order=order, product=product, quantity=2)
    client.force_login(StaffFactory(is_superuser=False))
    cancel = reverse("dashboard:order_cancel", args=[order.order_number])

    # An empty or blank reason is refused, and nothing changes.
    for blank in ("", "   "):
        response = client.post(cancel, {"status": OrderStatus.PREPARING, "reason": blank})
        assert response.status_code == 200
        assert REASON_REQUIRED in response.content.decode()
        order.refresh_from_db()
        product.refresh_from_db()
        assert order.status == OrderStatus.PREPARING
        assert product.stock == 5
        assert not OrderStatusChange.objects.filter(order=order).exists()
        assert not StockMovement.objects.filter(order=order).exists()

    # With a reason, the order is cancelled and its stock comes back.
    response = client.post(
        cancel, {"status": OrderStatus.PREPARING, "reason": "Damaged in storage"}
    )
    assert response.status_code == 302
    order.refresh_from_db()
    product.refresh_from_db()
    assert order.status == OrderStatus.CANCELLED
    assert product.stock == 7
    restores = StockMovement.objects.filter(order=order, kind=MovementKind.CANCEL)
    assert [(m.product, m.change) for m in restores] == [(product, 2)]

    # The customer sees who cancelled it and why.
    client.force_login(customer)
    page = client.get(reverse("orders:detail", args=[order.order_number])).content.decode()
    assert "Cancelled by store: Damaged in storage" in page


def test_stale_status_change_is_refused(client):
    order = OrderFactory(status=OrderStatus.PLACED)
    other_client = Client()
    client.force_login(StaffFactory(is_superuser=False))
    other_client.force_login(StaffFactory(is_superuser=False))
    advance = reverse("dashboard:order_advance", args=[order.order_number])
    # Both staff members are looking at the order page while it shows Placed.
    seen = {"status": OrderStatus.PLACED}

    first = client.post(advance, seen, follow=True)
    second = other_client.post(advance, seen, follow=True)

    order.refresh_from_db()
    assert order.status == OrderStatus.PREPARING  # not skipped on to Ready
    changes = OrderStatusChange.objects.filter(order=order)
    assert [(c.old_status, c.new_status) for c in changes] == [
        (OrderStatus.PLACED, OrderStatus.PREPARING)
    ]
    assert f"Order {order.order_number} is now Preparing." in page_messages(first)
    assert page_messages(second) == [
        f"Order {order.order_number} has changed since you opened it: it is now Preparing. "
        "Nothing was changed, so check the order and try again."
    ]


def page_messages(response) -> list[str]:
    return [str(m) for m in response.context["messages"]]
