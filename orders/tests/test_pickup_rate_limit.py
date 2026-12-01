"""Brute-force protection for pickup codes (Phase 10).

After ``PICKUP_FAILURE_LIMIT`` failed checks or confirms within
``PICKUP_FAILURE_WINDOW``, a staff member's pickup checks are paused, even for
a correct code, until enough failures are older than the window. Paused
attempts aren't counted, so the pause always ends on its own. The
simultaneous-request test is in ``test_pickup_concurrency.py``.
"""

import logging
from datetime import UTC, datetime, timedelta

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from accounts.tests.factories import StaffFactory
from orders.models import OrderStatus, OrderStatusChange, PickupFailure
from orders.services import (
    PICKUP_FAILURE_LIMIT,
    PICKUP_FAILURE_WINDOW,
    HandoverRefused,
    PickupOutcome,
    check_pickup_code,
    confirm_handover,
)
from orders.tests.factories import OrderFactory, OrderLineFactory

pytestmark = pytest.mark.django_db

CODE = "K7F29Q"
WRONG = "ABC-234"  # well-formed, but no order has it


class Clock:
    """A controllable ``timezone.now()``."""

    def __init__(self):
        self.now = datetime(2026, 11, 30, 14, 0, tzinfo=UTC)

    def __call__(self):
        return self.now

    def advance(self, **kwargs):
        self.now += timedelta(**kwargs)


@pytest.fixture
def clock(monkeypatch):
    clock = Clock()
    monkeypatch.setattr("django.utils.timezone.now", clock)
    return clock


@pytest.fixture
def staff():
    return StaffFactory(is_superuser=False)


@pytest.fixture
def ready():
    order = OrderFactory(status=OrderStatus.READY, pickup_code=CODE)
    OrderLineFactory(order=order)
    return order


def fail(staff, times, typed=WRONG):
    for _ in range(times):
        assert not check_pickup_code(typed, user=staff).ok


def test_the_limit_is_reasonable():
    assert 5 <= PICKUP_FAILURE_LIMIT <= 20
    assert timedelta(minutes=15) == PICKUP_FAILURE_WINDOW


def test_below_the_limit_a_correct_code_still_works(clock, staff, ready):
    fail(staff, PICKUP_FAILURE_LIMIT - 1)
    assert check_pickup_code(CODE, user=staff).ok


def test_at_the_limit_even_a_correct_code_is_paused_without_a_lookup(clock, staff, ready):
    fail(staff, PICKUP_FAILURE_LIMIT)

    with CaptureQueriesContext(connection) as queries:
        check = check_pickup_code(CODE, user=staff)

    assert check.outcome == PickupOutcome.RATE_LIMITED
    assert check.order is None
    assert not [q for q in queries if '"orders_order"' in q["sql"]]
    assert check.message == (
        "Too many codes that didn't work. To protect customers' orders from guessing, "
        "pickup checks are paused for you for 15 more minutes. Nothing was checked."
    )


def test_confirm_handover_is_paused_too_and_changes_nothing(clock, staff, ready):
    fail(staff, PICKUP_FAILURE_LIMIT)

    with pytest.raises(HandoverRefused) as refused:
        confirm_handover(CODE, user=staff)

    assert refused.value.check.outcome == PickupOutcome.RATE_LIMITED
    ready.refresh_from_db()
    assert ready.status == OrderStatus.READY
    assert not OrderStatusChange.objects.exists()


@pytest.mark.parametrize(
    "bad",
    ["K7F-29O", "K7", "#" * 25, "K7F29Q" + "-" * 20],
    ids=["look-alike", "short", "long", "padded"],
)
def test_malformed_input_counts_and_cannot_get_round_the_pause(clock, staff, ready, bad):
    fail(staff, PICKUP_FAILURE_LIMIT, typed=bad)

    assert check_pickup_code(bad, user=staff).outcome == PickupOutcome.RATE_LIMITED
    assert check_pickup_code(CODE, user=staff).outcome == PickupOutcome.RATE_LIMITED


def test_refused_confirms_count(clock, staff):
    OrderFactory(status=OrderStatus.PREPARING, pickup_code=CODE)
    for _ in range(PICKUP_FAILURE_LIMIT):
        with pytest.raises(HandoverRefused):
            confirm_handover(CODE, user=staff)

    assert check_pickup_code(CODE, user=staff).outcome == PickupOutcome.RATE_LIMITED


@pytest.mark.parametrize(
    "status", [OrderStatus.PICKED_UP, OrderStatus.CANCELLED, OrderStatus.PLACED]
)
def test_codes_of_orders_that_cant_be_handed_over_count(clock, staff, status):
    OrderFactory(status=status, pickup_code=CODE)
    fail(staff, PICKUP_FAILURE_LIMIT, typed=CODE)
    assert check_pickup_code(CODE, user=staff).outcome == PickupOutcome.RATE_LIMITED


def test_successful_checks_dont_count(clock, staff, ready):
    for _ in range(PICKUP_FAILURE_LIMIT * 2):
        assert check_pickup_code(CODE, user=staff).ok
    assert not PickupFailure.objects.exists()


def test_the_pause_is_per_staff_member(clock, staff, ready):
    fail(staff, PICKUP_FAILURE_LIMIT)
    assert check_pickup_code(CODE, user=StaffFactory()).ok


def test_access_resumes_when_the_window_expires(clock, staff, ready):
    fail(staff, PICKUP_FAILURE_LIMIT)

    clock.advance(minutes=14, seconds=59)
    paused = check_pickup_code(CODE, user=staff)
    assert paused.outcome == PickupOutcome.RATE_LIMITED
    assert paused.retry_minutes == 1

    clock.advance(seconds=1)
    assert check_pickup_code(CODE, user=staff).ok


def test_paused_attempts_dont_extend_the_pause(clock, staff, ready):
    """Hammering away while paused never makes it permanent."""
    fail(staff, PICKUP_FAILURE_LIMIT)
    for _ in range(14):
        clock.advance(minutes=1)
        assert check_pickup_code(WRONG, user=staff).outcome == PickupOutcome.RATE_LIMITED
        with pytest.raises(HandoverRefused):
            confirm_handover(CODE, user=staff)
    assert PickupFailure.objects.filter(user=staff).count() == PICKUP_FAILURE_LIMIT

    clock.advance(minutes=1)
    assert check_pickup_code(CODE, user=staff).ok


def test_the_window_slides_with_spread_out_failures(clock, staff, ready):
    fail(staff, 1)  # at 14:00
    clock.advance(minutes=10)
    fail(staff, PICKUP_FAILURE_LIMIT - 1)  # at 14:10: now at the limit

    paused = check_pickup_code(CODE, user=staff)
    assert paused.retry_minutes == 5  # the 14:00 failure expires at 14:15

    clock.advance(minutes=5)
    assert check_pickup_code(CODE, user=staff).ok
    fail(staff, 1)  # back at the limit with the 14:10 ones
    assert check_pickup_code(CODE, user=staff).outcome == PickupOutcome.RATE_LIMITED


def test_expired_failures_are_deleted(clock, staff, ready):
    other = StaffFactory()
    fail(other, 3)
    clock.advance(minutes=5)
    fail(staff, 2)
    clock.advance(minutes=10)  # other's are now 15 minutes old; staff's 10

    check_pickup_code(CODE, user=StaffFactory())

    assert set(PickupFailure.objects.values_list("user", flat=True)) == {staff.pk}
    assert PickupFailure.objects.count() == 2


def test_failures_store_no_code(clock, staff):
    fail(staff, 1)
    fields = {f.name for f in PickupFailure._meta.get_fields()}
    assert fields == {"id", "user", "failed_at"}


def test_reaching_the_limit_is_logged_once_without_the_code(clock, staff, ready, caplog):
    with caplog.at_level(logging.DEBUG):
        fail(staff, PICKUP_FAILURE_LIMIT + 3)

    warnings = [r.getMessage() for r in caplog.records if r.levelno >= logging.WARNING]
    assert warnings == [
        f"Pickup checks paused for staff user {staff.pk} after {PICKUP_FAILURE_LIMIT} "
        "failed codes in 15 minutes."
    ]
    text = " ".join(r.getMessage() for r in caplog.records).upper()
    assert "ABC234" not in text and "ABC-234" not in text
