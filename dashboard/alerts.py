"""The staff alert pop-up: "3 new orders · 2 low stock" (Phase 15).

The pop-up counts orders in Placed and active products at or below their
low-stock threshold. Each staff member can dismiss it or snooze it; that
choice is stored per staff member in ``AlertState`` and never changes the
counts themselves, so "Orders (N)" and the Low Stock badges always show.

Rules (``alert_display()``) are documented in ``docs/business-rules.md``.
"""

from dataclasses import dataclass
from datetime import datetime, time, timedelta
from enum import StrEnum
from zoneinfo import ZoneInfo

from django.conf import settings
from django.core import signing
from django.core.exceptions import PermissionDenied
from django.db.models import Value
from django.db.models.functions import Least
from django.utils import timezone

from catalog.models import Product
from orders.models import Order

from .models import AlertState

# How often the pop-up asks the server for new counts.
POLL_SECONDS = 30

# A dismissed pop-up comes back after this long if there is still something to report.
DISMISS_REMINDER = timedelta(minutes=15)

# Salt for the signed snapshot of what a staff member was shown.
SNAPSHOT_SALT = "dashboard.alerts.snapshot"


@dataclass(frozen=True)
class AlertCounts:
    """What the pop-up reports: orders in Placed, and active products running low."""

    new_orders: int
    low_stock: int

    @property
    def any(self) -> bool:
        """Whether there is anything to report."""
        return bool(self.new_orders or self.low_stock)


class AlertDisplay(StrEnum):
    VISIBLE = "visible"  # the pop-up with its counts and buttons
    SNOOZED = "snoozed"  # one quiet line: snoozed until …, with "Resume alerts"
    HIDDEN = "hidden"  # nothing (dismissed, or nothing to report)


@dataclass(frozen=True)
class Alert:
    """The pop-up for one staff member right now."""

    counts: AlertCounts
    display: AlertDisplay
    snoozed_until: datetime | None = None  # set only while snoozed

    @property
    def snapshot(self) -> dict:
        """Everything the pop-up shows, as plain values (signed into the page)."""
        return {
            "display": str(self.display),
            "new_orders": self.counts.new_orders,
            "low_stock": self.counts.low_stock,
            "snoozed_until": self.snoozed_until.isoformat() if self.snoozed_until else None,
        }


def current_counts() -> AlertCounts:
    """Orders in Placed, and active products at or below their threshold (out of stock too)."""
    return AlertCounts(
        new_orders=Order.objects.placed().count(),
        low_stock=Product.objects.active().low_stock().count(),
    )


def alert_display(counts: AlertCounts, state: AlertState | None, now) -> AlertDisplay:
    """Whether the pop-up shows, given the counts now and the staff member's state.

    In order: a snooze that hasn't ended wins over everything, even rising
    counts (only the quiet "snoozed until" line shows); nothing to report hides
    it; a dismissal hides it until a count rises above what was dismissed, or
    until 15 minutes have passed; otherwise it shows.
    """
    if state is not None and state.snoozed_until is not None and now < state.snoozed_until:
        return AlertDisplay.SNOOZED
    if not counts.any:
        return AlertDisplay.HIDDEN
    if state is not None and state.dismissed_at is not None:
        # Something new since the dismissal brings it straight back; otherwise
        # it returns as a reminder once 15 minutes have passed.
        rose = (
            counts.new_orders > state.dismissed_new_orders
            or counts.low_stock > state.dismissed_low_stock
        )
        if not rose and now < state.dismissed_at + DISMISS_REMINDER:
            return AlertDisplay.HIDDEN
    return AlertDisplay.VISIBLE


def require_staff(user) -> None:
    """Only active staff have an alert pop-up."""
    if not (user.is_authenticated and user.is_active and user.is_staff):
        raise PermissionDenied("Only active staff have dashboard alerts.")


def alert_for(user) -> Alert:
    """The pop-up for ``user`` (active staff) right now."""
    require_staff(user)
    counts = current_counts()
    state = AlertState.objects.filter(user=user).first()
    if state is not None:
        follow_counts_down(state, counts)
    display = alert_display(counts, state, timezone.now())
    snoozed_until = state.snoozed_until if display == AlertDisplay.SNOOZED else None
    return Alert(counts=counts, display=display, snoozed_until=snoozed_until)


def follow_counts_down(state: AlertState, counts: AlertCounts) -> None:
    """Lower the dismissed counts to the real ones when those have fallen.

    Dismissed at "3 new orders", one prepared (2), then a new one arrives (3):
    that new order must bring the pop-up back, so the dismissal now counts from
    2. Counts are only ever lowered, in one conditional UPDATE (``Least``), so
    a dismissal saved at the same moment is never raised or lost. Nothing is
    written when no count has fallen.
    """
    if (
        state.dismissed_new_orders <= counts.new_orders
        and state.dismissed_low_stock <= counts.low_stock
    ):
        return
    AlertState.objects.filter(pk=state.pk).update(
        dismissed_new_orders=Least("dismissed_new_orders", Value(counts.new_orders)),
        dismissed_low_stock=Least("dismissed_low_stock", Value(counts.low_stock)),
    )
    state.dismissed_new_orders = min(state.dismissed_new_orders, counts.new_orders)
    state.dismissed_low_stock = min(state.dismissed_low_stock, counts.low_stock)


def dismiss(user, shown: AlertCounts) -> AlertState:
    """Hide the pop-up for ``user``, remembering the counts they were ``shown``.

    ``shown`` comes from the signed snapshot of the pop-up the staff member
    saw, never a fresh count, so an order that arrived after their last poll
    still brings it straight back. One row per staff member; under SQLite's
    IMMEDIATE transactions simultaneous presses are applied one after the other.
    """
    require_staff(user)
    state, _ = AlertState.objects.update_or_create(
        user=user,
        defaults={
            "dismissed_at": timezone.now(),
            "dismissed_new_orders": shown.new_orders,
            "dismissed_low_stock": shown.low_stock,
            "snoozed_until": None,
        },
    )
    return state


class SnoozeLength(StrEnum):
    HOUR = "hour"  # for 1 hour
    DAY = "day"  # until the end of the day (midnight, shop time)


SNOOZE_HOUR = timedelta(hours=1)


def shop_timezone() -> ZoneInfo:
    """The shop's time zone (``TIME_ZONE``, America/Chicago), for "the end of the day"."""
    return ZoneInfo(settings.TIME_ZONE)


def end_of_day(now: datetime) -> datetime:
    """The next midnight in the shop's time zone after the aware datetime ``now``.

    Built from the local calendar date, not by adding 24 hours, so it is right
    on the days the clocks change.
    """
    zone = shop_timezone()
    tomorrow = now.astimezone(zone).date() + timedelta(days=1)
    return datetime.combine(tomorrow, time.min, tzinfo=zone)


def snooze(user, length: SnoozeLength) -> datetime:
    """Hide the pop-up for ``user`` for 1 hour or until the end of the day; return when it ends.

    A snooze replaces any dismissal, so when it ends the pop-up shows if
    there is still something to report.
    """
    require_staff(user)
    now = timezone.now()
    until = now + SNOOZE_HOUR if SnoozeLength(length) == SnoozeLength.HOUR else end_of_day(now)
    AlertState.objects.update_or_create(
        user=user, defaults={"snoozed_until": until, "dismissed_at": None}
    )
    return until


def resume(user) -> None:
    """End ``user``'s snooze now, so the pop-up shows again if there is something to report."""
    require_staff(user)
    AlertState.objects.filter(user=user).update(snoozed_until=None)


# --- The signed snapshot -----------------------------------------------------------


def sign_snapshot(user, alert: Alert) -> str:
    """The snapshot of what ``user`` is shown, signed so it can't be casually edited."""
    return signing.dumps({"user": user.pk, **alert.snapshot}, salt=SNAPSHOT_SALT)


def read_snapshot(user, token: str) -> dict | None:
    """The snapshot ``user`` posted back, or None if it is missing, edited or someone else's."""
    try:
        payload = signing.loads(token or "", salt=SNAPSHOT_SALT)
    except signing.BadSignature:
        return None
    if not isinstance(payload, dict) or payload.get("user") != user.pk:
        return None
    return payload


def shown_counts(user, token: str) -> AlertCounts | None:
    """The counts ``user`` was shown on a visible pop-up, from its signed snapshot."""
    payload = read_snapshot(user, token)
    if payload is None or payload.get("display") != AlertDisplay.VISIBLE:
        return None
    new_orders, low_stock = payload.get("new_orders"), payload.get("low_stock")
    if not all(
        isinstance(n, int) and not isinstance(n, bool) and n >= 0 for n in (new_orders, low_stock)
    ):
        return None
    return AlertCounts(new_orders=new_orders, low_stock=low_stock)
