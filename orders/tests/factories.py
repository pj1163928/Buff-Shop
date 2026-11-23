import uuid
from decimal import Decimal

import factory

from accounts.tests.factories import UserFactory
from catalog.tests.factories import ProductFactory
from orders.codes import new_pickup_code
from orders.models import Order, OrderLine, format_order_number


class OrderFactory(factory.django.DjangoModelFactory):
    """A Placed order, written straight to the database: no stock is deducted.

    Use ``orders.services.place_order()`` when a test needs real checkout.
    """

    class Meta:
        model = Order

    order_number = factory.Sequence(lambda n: format_order_number(2026, 90_000 + n))
    user = factory.SubFactory(UserFactory)
    pickup_code = factory.LazyFunction(new_pickup_code)
    submission_token = factory.LazyFunction(uuid.uuid4)


class OrderLineFactory(factory.django.DjangoModelFactory):
    """One line of an order, with its snapshot taken from the product."""

    class Meta:
        model = OrderLine

    order = factory.SubFactory(OrderFactory)
    product = factory.SubFactory(ProductFactory)
    product_name = factory.LazyAttribute(lambda line: line.product.title)
    unit_price = factory.LazyAttribute(lambda line: line.product.price or Decimal("0.00"))
    quantity = 1
