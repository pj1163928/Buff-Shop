"""Orders, their lines and their numbers.

An order is created only by ``orders.services.place_order()``, which deducts its
stock in the same transaction. Each line keeps a snapshot of the product's name
and unit price, so later price changes never change what a customer owes.

An order's status changes only through ``orders.services.change_status()``,
which follows the transition table (``orders.transitions``) and writes one
append-only ``OrderStatusChange`` row per change.

The pickup code is private (see ``orders.codes``): ``__str__`` and every
message show the order number, never the code.
"""

from decimal import Decimal

from django.conf import settings
from django.db import models
from django.db.models import F, Q
from django.db.models.functions import Length, Upper
from django.db.models.lookups import Exact
from django.utils import timezone

from catalog.models import Product
from stock.models import ImmutableHistoryError

from .codes import PICKUP_CODE_LENGTH, format_pickup_code


class OrderStatus(models.TextChoices):
    """Where an order is. The allowed moves between them are in ``orders.transitions``."""

    PLACED = "placed", "Placed"
    PREPARING = "preparing", "Preparing"
    READY = "ready", "Ready for Pick Up"
    PICKED_UP = "picked_up", "Picked Up"
    CANCELLED = "cancelled", "Cancelled"


class CancellationSource(models.TextChoices):
    """Who cancelled an order, as the customer is told."""

    CUSTOMER = "customer", "Customer"
    STORE = "store", "Store"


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


# Not yet collected or cancelled.
OPEN_STATUSES = (OrderStatus.PLACED, OrderStatus.PREPARING, OrderStatus.READY)


class OrderQuerySet(models.QuerySet):
    def for_user(self, user) -> "OrderQuerySet":
        """Only ``user``'s orders. Every customer order lookup starts here."""
        return self.filter(user=user)

    def placed(self) -> "OrderQuerySet":
        """Orders in Placed: new orders that staff haven't started yet ("Orders (N)")."""
        return self.filter(status=OrderStatus.PLACED)

    def open(self) -> "OrderQuerySet":
        """Orders still in progress: Placed, Preparing or Ready for Pick Up."""
        return self.filter(status__in=OPEN_STATUSES)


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
    # Set only by orders.services.change_status(), together with the status.
    cancellation_source = models.CharField(
        max_length=10, choices=CancellationSource.choices, blank=True, editable=False
    )
    # The store's reason, shown to the customer. Empty for a customer cancel.
    cancellation_reason = models.CharField(max_length=200, blank=True, editable=False)

    objects = OrderQuerySet.as_manager()

    class Meta:
        ordering = ["-placed_at", "-pk"]
        constraints = [
            # A cancelled order always says who cancelled it; any other order has no
            # cancellation details.
            models.CheckConstraint(
                condition=(
                    (models.Q(status="cancelled") & ~models.Q(cancellation_source=""))
                    | (
                        ~models.Q(status="cancelled")
                        & models.Q(cancellation_source="", cancellation_reason="")
                    )
                ),
                name="orders_order_cancellation_matches_status",
            ),
            # Every stored code is already normalised (6 characters, upper case,
            # no hyphen or space, none of the look-alikes 0/O/1/I), so a typed
            # code, normalised the same way, can only ever match exactly. With
            # the unique constraint on the field, one code means one order.
            models.CheckConstraint(
                condition=Q(
                    Exact(Length("pickup_code"), PICKUP_CODE_LENGTH),
                    Exact(F("pickup_code"), Upper("pickup_code")),
                    *(~Q(pickup_code__contains=ch) for ch in "- 01IO"),
                ),
                name="orders_order_pickup_code_normalised",
            ),
        ]

    def __str__(self) -> str:
        return self.order_number

    @property
    def cancellation_display(self) -> str:
        """Who cancelled the order and why, as the customer sees it. Empty if not cancelled."""
        if self.cancellation_source == CancellationSource.CUSTOMER:
            return "Cancelled by customer"
        if self.cancellation_source == CancellationSource.STORE:
            if self.cancellation_reason:
                return f"Cancelled by store: {self.cancellation_reason}"
            return "Cancelled by store"
        return ""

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


class OrderStatusChangeQuerySet(models.QuerySet):
    """Read-only in bulk: ``update()``, ``bulk_update()`` and ``delete()`` refuse."""

    def update(self, **kwargs):
        raise ImmutableHistoryError("Order history can't be edited.")

    def bulk_update(self, objs, fields, batch_size=None):
        raise ImmutableHistoryError("Order history can't be edited.")

    def delete(self):
        raise ImmutableHistoryError("Order history can't be deleted.")


class OrderStatusChange(models.Model):
    """One change to an order's status: who, when, from what, to what, and why.

    Written only by ``orders.services.change_status()``, in the same transaction
    as the change itself. Append-only, like stock history.
    """

    order = models.ForeignKey(Order, on_delete=models.PROTECT, related_name="status_changes")
    old_status = models.CharField(max_length=10, choices=OrderStatus.choices)
    new_status = models.CharField(max_length=10, choices=OrderStatus.choices)
    changed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="order_status_changes"
    )
    changed_at = models.DateTimeField(default=timezone.now, editable=False)
    reason = models.CharField(max_length=200, blank=True)
    # A superuser override (Phase 17) rather than a move from the transition table.
    is_override = models.BooleanField(default=False)

    objects = OrderStatusChangeQuerySet.as_manager()

    class Meta:
        ordering = ["-changed_at", "-pk"]
        constraints = [
            models.CheckConstraint(
                condition=~models.Q(old_status=models.F("new_status")),
                name="orders_status_change_changes_status",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.order}: {self.get_old_status_display()} → {self.get_new_status_display()}"

    def save(self, *args, **kwargs) -> None:
        """Insert only: an existing history row is never saved again."""
        if not self._state.adding:
            raise ImmutableHistoryError("Order history can't be edited.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ImmutableHistoryError("Order history can't be deleted.")


class PickupFailure(models.Model):
    """One pickup code check or Confirm Handover by a staff member that didn't match a Ready order.

    Used only to pause pickup checks after too many failures (brute-force
    protection, ``orders.services``). It never stores the code that was typed.
    Rows older than the window are deleted on the next check, so the table
    stays small.
    """

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="pickup_failures"
    )
    failed_at = models.DateTimeField(db_index=True)

    class Meta:
        ordering = ["failed_at", "pk"]
        indexes = [models.Index(fields=["user", "failed_at"], name="orders_pickupfail_user_at")]

    def __str__(self) -> str:
        return f"Failed pickup check by user {self.user_id} at {self.failed_at:%Y-%m-%d %H:%M}"
