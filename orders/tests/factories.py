import uuid
from decimal import Decimal

import factory

from accounts.tests.factories import UserFactory
from catalog.tests.factories import ProductFactory
from orders.codes import new_pickup_code
from orders.models import (
    CancellationSource,
    Order,
    OrderLine,
    OrderStatus,
    format_order_number,
)


class OrderFactory(factory.django.DjangoModelFactory):
    """An order (Placed unless ``status`` says otherwise), written straight to the
    database: no stock is deducted and no status history is written.

    Use ``orders.services.place_order()`` when a test needs real checkout, and
    ``orders.services.change_status()`` for a real status change. A Cancelled
    order is marked as cancelled by the customer, as the database requires.
    """

    class Meta:
        model = Order

    order_number = factory.Sequence(lambda n: format_order_number(2026, 90_000 + n))
    user = factory.SubFactory(UserFactory)
    pickup_code = factory.LazyFunction(new_pickup_code)
    submission_token = factory.LazyFunction(uuid.uuid4)
    status = OrderStatus.PLACED
    cancellation_source = factory.LazyAttribute(
        lambda o: CancellationSource.CUSTOMER if o.status == OrderStatus.CANCELLED else ""
    )


class OrderLineFactory(factory.django.DjangoModelFactory):
    """One line of an order, with its snapshot taken from the product."""

    class Meta:
        model = OrderLine

    order = factory.SubFactory(OrderFactory)
    product = factory.SubFactory(ProductFactory)
    product_name = factory.LazyAttribute(lambda line: line.product.title)
    unit_price = factory.LazyAttribute(lambda line: line.product.price or Decimal("0.00"))
    quantity = 1
