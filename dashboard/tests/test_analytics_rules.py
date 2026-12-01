"""The two Phase 16 TDD rules for analytics.

1. Revenue splits into Collected and Pending from the lines' saved prices,
   leaving cancelled orders out of both.
2. Best-sellers ignore cancelled orders.
"""

from decimal import Decimal

import pytest

from catalog.models import Product
from catalog.tests.factories import ProductFactory
from dashboard.analytics import Period, analytics_for
from orders.models import OrderStatus
from orders.tests.factories import OrderFactory, OrderLineFactory

pytestmark = pytest.mark.django_db


def order_with(status: OrderStatus, *lines: tuple[Product, str, int]):
    """An order in ``status`` with (product, saved unit price, quantity) lines."""
    order = OrderFactory(status=status)
    for product, unit_price, quantity in lines:
        OrderLineFactory(
            order=order, product=product, unit_price=Decimal(unit_price), quantity=quantity
        )
    return order


def test_revenue_split_collected_and_pending():
    # Prices like 0.10 and 0.20 can't be stored exactly as floating point, so a
    # float sum would be off by a fraction of a cent.
    hoodie = ProductFactory(price=Decimal("19.99"))
    pencil = ProductFactory(price=Decimal("0.10"))
    eraser = ProductFactory(price=Decimal("0.20"))

    # Collected: Picked Up only. 3 × 19.99 + 0.10 + 0.20 = 60.27
    order_with(OrderStatus.PICKED_UP, (hoodie, "19.99", 3), (pencil, "0.10", 1))
    order_with(OrderStatus.PICKED_UP, (eraser, "0.20", 1))
    # Pending: Placed, Preparing and Ready. 19.99 + 7 × 0.10 + 2 × 0.20 + 2 × 19.99 = 61.07
    order_with(OrderStatus.PLACED, (hoodie, "19.99", 1))
    order_with(OrderStatus.PREPARING, (pencil, "0.10", 7))
    order_with(OrderStatus.READY, (eraser, "0.20", 2), (hoodie, "19.99", 2))
    # Cancelled: in neither.
    order_with(OrderStatus.CANCELLED, (hoodie, "19.99", 10), (pencil, "0.10", 5))

    # The shop changes its prices after all of these were ordered.
    Product.objects.filter(pk=hoodie.pk).update(price=Decimal("99.00"))
    Product.objects.filter(pk=pencil.pk).update(price=Decimal("1.00"))
    Product.objects.filter(pk=eraser.pk).update(price=Decimal("0.01"))

    revenue = analytics_for(Period.ALL).revenue

    assert revenue.collected == Decimal("60.27")
    assert revenue.pending == Decimal("61.07")
    assert isinstance(revenue.collected, Decimal) and isinstance(revenue.pending, Decimal)
    # Money keeps its cents: shown as 60.27, never 60.2700000001 or 60.3.
    assert str(revenue.collected) == "60.27" and str(revenue.pending) == "61.07"


def test_best_sellers_exclude_cancelled():
    product_a = ProductFactory(title="A product")
    product_b = ProductFactory(title="B product")
    # A: 5 units in a cancelled order, 1 in a Placed order.
    order_with(OrderStatus.CANCELLED, (product_a, "10.00", 5))
    order_with(OrderStatus.PLACED, (product_a, "10.00", 1))
    # B: 3 units across two Placed orders.
    order_with(OrderStatus.PLACED, (product_b, "10.00", 2))
    order_with(OrderStatus.PLACED, (product_b, "10.00", 1))

    best = analytics_for(Period.ALL).best_sellers

    assert [(row.rank, row.product, row.units) for row in best] == [
        (1, product_b, 3),
        (2, product_a, 1),
    ]
