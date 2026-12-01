"""Shop analytics for staff (Phase 16): revenue, order counts, best-sellers, low stock.

Revenue, order counts and best-sellers cover one period, filtered on each
order's placed date. A period is a half-open interval in shop time
(America/Chicago): ``start <= placed_at < next_start``. The low-stock list is
always what is low right now.

Rules are documented in ``docs/business-rules.md#analytics``:

* **Collected** revenue is Picked Up orders, **Pending** is Placed, Preparing
  and Ready for Pick Up orders, and Cancelled orders count in neither. Both are
  added up from each order line's saved unit price and quantity, never the
  product's current price, in ``Decimal`` (never floating point).
* **Best-sellers** rank products by units sold across orders that aren't
  cancelled, ties by current product name, at most five. Inactive products
  still count.
"""

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from decimal import Decimal

from django.db import models
from django.utils import timezone

from catalog.models import Product
from orders.models import OPEN_STATUSES, Order, OrderLine, OrderStatus

from .alerts import shop_timezone

# Orders whose money has been taken at the counter.
COLLECTED_STATUSES = (OrderStatus.PICKED_UP,)
# Orders whose money is still expected at pickup.
PENDING_STATUSES = OPEN_STATUSES

# How many best-sellers the page lists.
BEST_SELLER_LIMIT = 5


class Period(models.TextChoices):
    """The periods staff can choose. Weeks start on Monday, in shop time."""

    WEEK = "week", "This week"
    MONTH = "month", "This month"
    ALL = "all", "All time"


DEFAULT_PERIOD = Period.ALL


def parse_period(value: str | None) -> Period:
    """The period named by ``value`` (from ``?period=``); anything unknown is All time."""
    return Period(value) if value in Period.values else DEFAULT_PERIOD


@dataclass(frozen=True)
class DateRange:
    """A half-open interval of time: ``start <= moment < end``."""

    start: datetime
    end: datetime

    def __contains__(self, moment: datetime) -> bool:
        return self.start <= moment < self.end

    @property
    def first_day(self) -> date:
        """The first day covered, in shop time."""
        return timezone.localtime(self.start, shop_timezone()).date()

    @property
    def last_day(self) -> date:
        """The last day covered, in shop time (``end`` is the next period's 00:00)."""
        return timezone.localtime(self.end, shop_timezone()).date() - timedelta(days=1)


def _local_midnight(day: date) -> datetime:
    """00:00 shop time on ``day``, timezone-aware (right on clock-change days)."""
    return datetime.combine(day, time.min, tzinfo=shop_timezone())


def period_range(period: Period, now: datetime | None = None) -> DateRange | None:
    """The interval ``period`` covers at ``now``, or None for All time.

    This week runs from Monday 00:00 to the next Monday 00:00, and this month
    from the 1st at 00:00 to the next 1st at 00:00, both in shop time.
    """
    if period == Period.ALL:
        return None
    today = timezone.localtime(now or timezone.now(), shop_timezone()).date()
    if period == Period.WEEK:
        monday = today - timedelta(days=today.weekday())
        return DateRange(_local_midnight(monday), _local_midnight(monday + timedelta(days=7)))
    first = today.replace(day=1)
    next_first = (first + timedelta(days=32)).replace(day=1)
    return DateRange(_local_midnight(first), _local_midnight(next_first))


def orders_in(placed: DateRange | None) -> models.QuerySet:
    """Every order placed within ``placed`` (every order for None)."""
    orders = Order.objects.order_by()
    if placed is not None:
        orders = orders.filter(placed_at__gte=placed.start, placed_at__lt=placed.end)
    return orders


@dataclass(frozen=True)
class Revenue:
    """Money taken (Collected) and still expected at pickup (Pending)."""

    collected: Decimal
    pending: Decimal


@dataclass(frozen=True)
class StatusCount:
    status: OrderStatus
    count: int


@dataclass(frozen=True)
class BestSeller:
    rank: int
    product: Product
    units: int


def revenue(orders: models.QuerySet) -> Revenue:
    """Collected and Pending revenue of ``orders``, from their lines' saved prices.

    Each line's saved unit price (a ``Decimal``) times its quantity, added up
    in Python: SQLite would add decimals up as floating point. Cancelled
    orders count in neither figure.
    """
    collected = pending = Decimal("0.00")
    lines = OrderLine.objects.filter(
        order__in=orders, order__status__in=COLLECTED_STATUSES + PENDING_STATUSES
    ).values_list("order__status", "unit_price", "quantity")
    for status, unit_price, quantity in lines:
        if status in COLLECTED_STATUSES:
            collected += unit_price * quantity
        else:
            pending += unit_price * quantity
    return Revenue(collected=collected, pending=pending)


def status_counts(orders: models.QuerySet) -> list[StatusCount]:
    """How many of ``orders`` are in each status: all five, in flow order, zeros included."""
    counts = dict(orders.values_list("status").annotate(n=models.Count("pk")))
    return [StatusCount(status, counts.get(status.value, 0)) for status in OrderStatus]


def best_sellers(orders: models.QuerySet, limit: int = BEST_SELLER_LIMIT) -> list[BestSeller]:
    """The products with the most units sold in ``orders`` that aren't cancelled.

    Ranked by units (most first), ties by current product name, at most
    ``limit``. Inactive products with sales are included; staff see them
    labelled Inactive.
    """
    rows = (
        OrderLine.objects.filter(order__in=orders)
        .exclude(order__status=OrderStatus.CANCELLED)
        .values("product")
        .annotate(units=models.Sum("quantity"))
        .order_by("-units", "product__title", "product")[:limit]
    )
    units = {row["product"]: row["units"] for row in rows}
    products = Product.objects.select_related("category").in_bulk(units)
    return [
        BestSeller(rank, products[pk], count)
        for rank, (pk, count) in enumerate(units.items(), start=1)
    ]


def low_stock_products() -> list[Product]:
    """Active products at or below their own threshold, out of stock first, then by name."""
    return list(
        Product.objects.active()
        .low_stock()
        .select_related("category")
        .order_by("stock", "title", "pk")
    )


@dataclass(frozen=True)
class Analytics:
    """Everything the analytics page shows for one period."""

    period: Period
    placed: DateRange | None  # None for All time
    revenue: Revenue
    status_counts: list[StatusCount]
    best_sellers: list[BestSeller]
    low_stock: list[Product]

    @property
    def total_orders(self) -> int:
        """Every order in the period, cancelled ones included."""
        return sum(row.count for row in self.status_counts)


def analytics_for(period: Period, now: datetime | None = None) -> Analytics:
    """The analytics page's figures for ``period`` at ``now`` (default: the current time)."""
    placed = period_range(period, now)
    orders = orders_in(placed)
    return Analytics(
        period=period,
        placed=placed,
        revenue=revenue(orders),
        status_counts=status_counts(orders),
        best_sellers=best_sellers(orders),
        low_stock=low_stock_products(),
    )
