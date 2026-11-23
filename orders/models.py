"""Orders, their lines and their numbers.

An order is created only by ``orders.services.place_order()``, which deducts its
stock in the same transaction. Each line keeps a snapshot of the product's name
and unit price, so later price changes never change what a customer owes.

The pickup code is private (see ``orders.codes``): ``__str__`` and every
message show the order number, never the code.
"""

from decimal import Decimal

from django.conf import settings
from django.db import models
from django.db.models import F
from django.utils import timezone

from catalog.models import Product

from .codes import format_pickup_code


class OrderStatus(models.TextChoices):
    """Where an order is. Phase 7 adds the table of allowed moves between them."""

    PLACED = "placed", "Placed"
    PREPARING = "preparing", "Preparing"
    READY = "ready", "Ready for Pick Up"
    PICKED_UP = "picked_up", "Picked Up"
    CANCELLED = "cancelled", "Cancelled"


def format_order_number(year: int, number: int) -> str:
    """``BUF-<year>-<5-digit sequence>``, e.g. ``BUF-2026-01042``."""
    return f"BUF-{year}-{number:05d}"


class OrderNumberSequence(models.Model):
    """The last order number used in each year. Numbers restart at 1 every year."""

    year = models.PositiveSmallIntegerField(unique=True)
    last_number = models.PositiveIntegerField(default=0)

    def __str__(self) -> str:
        return f"{self.year}: {self.last_number}"

    @classmethod
    def next_number(cls, year: int) -> int:
        """Advance ``year``'s sequence by one and return the new number.

        Call it inside the checkout transaction: in IMMEDIATE mode that holds
        SQLite's write lock, so two checkouts can't get the same number, and a
        checkout that rolls back gives its number back. The order number's
        unique constraint is the second safeguard.
        """
        cls.objects.get_or_create(year=year)
        cls.objects.filter(year=year).update(last_number=F("last_number") + 1)
        return cls.objects.values_list("last_number", flat=True).get(year=year)


class OrderQuerySet(models.QuerySet):
    def for_user(self, user) -> "OrderQuerySet":
        """Only ``user``'s orders. Every customer order lookup starts here."""
        return self.filter(user=user)


class Order(models.Model):
    """One customer order, paid in person at pickup."""

    order_number = models.CharField(max_length=20, unique=True, editable=False)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="orders"
    )
    status = models.CharField(
        max_length=10, choices=OrderStatus.choices, default=OrderStatus.PLACED
    )
    # Stored without the hyphen (K7F29Q). Unique among all orders, ever.
    pickup_code = models.CharField(max_length=6, unique=True, editable=False)
    placed_at = models.DateTimeField(default=timezone.now, editable=False)
    # From the Place Order form. Unique, so a repeated submit can't make a second order.
    submission_token = models.UUIDField(unique=True, editable=False)

    objects = OrderQuerySet.as_manager()

    class Meta:
        ordering = ["-placed_at", "-pk"]

    def __str__(self) -> str:
        return self.order_number

    @property
    def pickup_code_display(self) -> str:
        """The pickup code as customers see it: ``K7F-29Q``."""
        return format_pickup_code(self.pickup_code)

    @property
    def total(self) -> Decimal:
        """What the customer pays at pickup, from the lines' snapshot prices."""
        return sum((line.line_total for line in self.lines.all()), Decimal("0.00"))


class OrderLine(models.Model):
    """One product in an order, with its name and price as they were when ordered."""

    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name="lines")
    # Products are never hard-deleted, and an order line must keep its product.
    product = models.ForeignKey(Product, on_delete=models.PROTECT, related_name="order_lines")
    product_name = models.CharField(max_length=200)
    unit_price = models.DecimalField(max_digits=8, decimal_places=2)
    quantity = models.PositiveIntegerField()

    class Meta:
        ordering = ["product_name", "pk"]
        constraints = [
            models.UniqueConstraint(
                fields=["order", "product"], name="orders_orderline_unique_product"
            ),
            models.CheckConstraint(
                condition=models.Q(quantity__gte=1), name="orders_orderline_quantity_gte_1"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.quantity} × {self.product_name}"

    @property
    def line_total(self) -> Decimal:
        return self.unit_price * self.quantity
