"""Pickup verification in ``orders.services``: ``check_pickup_code()`` and
``confirm_handover()`` (Phase 10).

The view-level rules are in ``dashboard/tests/test_pickup_rules.py``; rate
limiting is in ``test_pickup_rate_limit.py``; real-thread races in
``test_pickup_concurrency.py``.
"""

import logging

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext

from accounts.tests.factories import StaffFactory, UserFactory
from catalog.tests.factories import ProductFactory
from orders.models import Order, OrderStatus, OrderStatusChange
from orders.services import (
    PICKUP_HANDOVER_REASON,
    HandoverRefused,
    PickupCheck,
    PickupOutcome,
    StaleStatus,
    TransitionRefused,
    change_status,
    check_pickup_code,
    confirm_handover,
)
from orders.tests.factories import OrderFactory, OrderLineFactory
from orders.transitions import Actor
from stock.models import StockMovement

pytestmark = pytest.mark.django_db

CODE = "K7F29Q"


@pytest.fixture
def staff():
    return StaffFactory(is_superuser=False)


@pytest.fixture
def product():
    return ProductFactory(stock=5)


@pytest.fixture
def ready(product):
    """A Ready order with code K7F29Q holding 2 units of ``product`` (stock 5)."""
    order = OrderFactory(status=OrderStatus.READY, pickup_code=CODE)
    OrderLineFactory(order=order, product=product, quantity=2)
    return order


def assert_stock_untouched(product, order):
    product.refresh_from_db()
    assert product.stock == 5
    assert not StockMovement.objects.filter(order=order).exists()


# --- Checking ----------------------------------------------------------------------


def test_check_finds_a_ready_order_and_changes_nothing(staff, ready, product):
    check = check_pickup_code("k7f-29q", user=staff)

    assert check.ok and check.order == ready
    ready.refresh_from_db()
    assert ready.status == OrderStatus.READY
    assert not OrderStatusChange.objects.exists()
    assert_stock_untouched(product, ready)


@pytest.mark.parametrize("typed", ["K7F-29O", "K7F-29", "K7F29QQ", "K7F#29", CODE + "-" * 15])
def test_invalid_input_is_refused_before_any_order_lookup(staff, ready, typed):
    with CaptureQueriesContext(connection) as queries:
        check = check_pickup_code(typed, user=staff)

    assert check.outcome == PickupOutcome.INVALID
    assert not [q for q in queries if '"orders_order"' in q["sql"]]


def test_raw_input_is_capped_before_normalising(staff, ready):
    # Normalised it would be the Ready order's code, but it is far too long to be typed.
    padded = "  K7F-29Q" + " " * 30
    assert check_pickup_code(padded, user=staff).outcome == PickupOutcome.INVALID
    assert check_pickup_code(" K7F-29Q ", user=staff).ok


def test_an_ambiguous_match_fails_safe(staff, monkeypatch, caplog):
    first, second = OrderFactory(status=OrderStatus.READY), OrderFactory(status=OrderStatus.READY)
    # Impossible while the constraints hold, so force the lookup to find two.
    monkeypatch.setattr("orders.services._orders_with_pickup_code", lambda code: [first, second])

    with caplog.at_level(logging.DEBUG):
        check = check_pickup_code("ABC-234", user=staff)
        with pytest.raises(HandoverRefused) as refused:
            confirm_handover("ABC-234", user=staff)

    assert check.outcome == refused.value.check.outcome == PickupOutcome.AMBIGUOUS
    assert check.order is None  # nothing about either order is shown
    assert set(Order.objects.values_list("status", flat=True)) == {OrderStatus.READY}
    assert not OrderStatusChange.objects.exists()
    errors = [r.getMessage() for r in caplog.records if r.levelno == logging.ERROR]
    assert errors and all(first.order_number in e and second.order_number in e for e in errors)
    assert all("ABC234" not in e and "ABC-234" not in e for e in errors)


@pytest.mark.parametrize("who", ["customer", "inactive-staff"])
def test_only_active_staff_can_check_or_confirm(who, ready, product):
    user = UserFactory() if who == "customer" else StaffFactory(is_active=False)
    with pytest.raises(TransitionRefused):
        check_pickup_code(CODE, user=user)
    with pytest.raises(TransitionRefused):
        confirm_handover(CODE, user=user)
    ready.refresh_from_db()
    assert ready.status == OrderStatus.READY
    assert_stock_untouched(product, ready)


# --- Confirming --------------------------------------------------------------------


def test_confirm_hands_over_with_one_history_row_and_no_stock_change(
    staff, ready, product, mailoutbox, django_capture_on_commit_callbacks
):
    with django_capture_on_commit_callbacks(execute=True):
        change = confirm_handover(" k7f-29q ", user=staff)

    ready.refresh_from_db()
    assert ready.status == OrderStatus.PICKED_UP
    assert (change.order, change.old_status, change.new_status) == (
        ready,
        OrderStatus.READY,
        OrderStatus.PICKED_UP,
    )
    assert (change.changed_by, change.reason, change.is_override) == (
        staff,
        PICKUP_HANDOVER_REASON,
        False,
    )
    assert OrderStatusChange.objects.count() == 1
    assert_stock_untouched(product, ready)
    assert mailoutbox == []  # only a move into Ready emails the customer


def test_handover_reason_never_contains_the_code(staff, ready):
    change = confirm_handover(CODE, user=staff)
    assert CODE not in change.reason.upper().replace("-", "")


def test_a_second_confirm_is_already_used_and_changes_nothing(staff, ready, product):
    confirm_handover(CODE, user=staff)

    with pytest.raises(HandoverRefused) as refused:
        confirm_handover(CODE, user=StaffFactory())

    assert refused.value.check.outcome == PickupOutcome.ALREADY_USED
    assert OrderStatusChange.objects.count() == 1
    assert_stock_untouched(product, ready)


def test_status_history_and_order_roll_back_together(staff, ready, product, monkeypatch):
    def broken_insert(**kwargs):
        raise RuntimeError("history insert failed")

    monkeypatch.setattr(OrderStatusChange.objects, "create", broken_insert)

    with pytest.raises(RuntimeError):
        confirm_handover(CODE, user=staff)

    ready.refresh_from_db()
    assert ready.status == OrderStatus.READY  # the UPDATE rolled back with the insert
    assert not OrderStatusChange.objects.exists()
    assert_stock_untouched(product, ready)


def test_a_status_change_inside_the_confirm_is_refused_safely(staff, ready, monkeypatch):
    """The order moves between the lookup and the conditional UPDATE: nothing is changed."""
    seen = PickupCheck(PickupOutcome.READY, Order.objects.get(pk=ready.pk))
    Order.objects.filter(pk=ready.pk).update(status=OrderStatus.PICKED_UP)
    monkeypatch.setattr("orders.services._look_up", lambda typed: seen)

    with pytest.raises(HandoverRefused) as refused:
        confirm_handover(CODE, user=staff)

    assert refused.value.check.outcome == PickupOutcome.ALREADY_USED
    assert not OrderStatusChange.objects.exists()


# --- The order changes between the preview and Confirm Handover ---------------------


def test_undone_after_the_preview_is_not_ready(staff, ready, product):
    assert check_pickup_code(CODE, user=staff).ok
    change_status(ready, OrderStatus.PREPARING, actor=Actor.STAFF, user=StaffFactory())

    with pytest.raises(HandoverRefused) as refused:
        confirm_handover(CODE, user=staff)

    assert refused.value.check.outcome == PickupOutcome.NOT_READY
    ready.refresh_from_db()
    assert ready.status == OrderStatus.PREPARING
    assert OrderStatusChange.objects.count() == 1  # only the undo
    assert_stock_untouched(product, ready)


def test_cancelled_after_the_preview_is_refused_and_stock_restored_once(staff, ready, product):
    assert check_pickup_code(CODE, user=staff).ok
    change_status(
        ready, OrderStatus.CANCELLED, actor=Actor.STAFF, user=StaffFactory(), reason="Damaged"
    )

    with pytest.raises(HandoverRefused) as refused:
        confirm_handover(CODE, user=staff)

    assert refused.value.check.outcome == PickupOutcome.CANCELLED
    product.refresh_from_db()
    assert product.stock == 7  # the cancel's restore, once; the refused handover added nothing
    assert StockMovement.objects.filter(order=ready).count() == 1


def test_bounced_back_to_ready_after_the_preview_can_be_handed_over(staff, ready):
    assert check_pickup_code(CODE, user=staff).ok
    other = StaffFactory()
    change_status(ready, OrderStatus.PREPARING, actor=Actor.STAFF, user=other)
    change_status(ready, OrderStatus.READY, actor=Actor.STAFF, user=other)

    confirm_handover(CODE, user=staff)

    ready.refresh_from_db()
    assert ready.status == OrderStatus.PICKED_UP


# --- After handover: final in the normal flow ---------------------------------------


@pytest.mark.parametrize(
    "target, actor",
    [
        (OrderStatus.CANCELLED, Actor.STAFF),
        (OrderStatus.CANCELLED, Actor.CUSTOMER),
        (OrderStatus.READY, Actor.STAFF),  # staff undo
    ],
    ids=["staff-cancel", "customer-cancel", "staff-undo"],
)
def test_a_picked_up_order_cant_be_cancelled_or_undone(staff, ready, product, target, actor):
    confirm_handover(CODE, user=staff)
    ready.refresh_from_db()
    user = ready.user if actor == Actor.CUSTOMER else staff

    with pytest.raises(TransitionRefused):
        change_status(ready, target, actor=actor, user=user, reason="Changed my mind")

    ready.refresh_from_db()
    assert ready.status == OrderStatus.PICKED_UP
    assert ready.cancellation_source == ""
    assert OrderStatusChange.objects.count() == 1
    assert_stock_untouched(product, ready)


def test_a_stale_cancel_from_before_the_handover_is_refused(staff, ready, product):
    stale_copy = Order.objects.get(pk=ready.pk)  # loaded while Ready
    confirm_handover(CODE, user=staff)

    with pytest.raises(StaleStatus):
        change_status(
            stale_copy, OrderStatus.CANCELLED, actor=Actor.STAFF, user=staff, reason="Too late"
        )

    ready.refresh_from_db()
    assert ready.status == OrderStatus.PICKED_UP
    assert_stock_untouched(product, ready)


@pytest.mark.parametrize("actor", [Actor.STAFF, Actor.PICKUP, Actor.CUSTOMER])
def test_change_status_never_reaches_picked_up(staff, ready, actor):
    user = ready.user if actor == Actor.CUSTOMER else staff
    with pytest.raises(TransitionRefused):
        change_status(ready, OrderStatus.PICKED_UP, actor=actor, user=user)
    ready.refresh_from_db()
    assert ready.status == OrderStatus.READY


def test_handover_follows_the_transition_table(staff, ready, monkeypatch):
    """confirm_handover() still asks the table: if it ever stopped allowing
    Ready → Picked Up for pickup verification, nothing would be handed over."""
    monkeypatch.setattr("orders.services.is_allowed", lambda old, new, actor: False)

    with pytest.raises(TransitionRefused):
        confirm_handover(CODE, user=staff)

    ready.refresh_from_db()
    assert ready.status == OrderStatus.READY
    assert not OrderStatusChange.objects.exists()


def test_a_ready_check_reads_as_ready_to_hand_over(staff, ready):
    check = check_pickup_code(CODE, user=staff)
    assert check.message == f"Ready to hand over. Order {ready.order_number} can be handed over."
    assert CODE not in check.message
