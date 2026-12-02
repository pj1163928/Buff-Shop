"""The superuser override through ``change_status(actor=Actor.OVERRIDE)`` (Phase 17).

The three TDD rules are in ``dashboard/tests/test_override_rules.py``. These
cover the rest: who may override, reasons, what the customer sees, the pickup
code after an override out of Picked Up, the Ready email and stock.
"""

import pytest
from django.db import transaction

from accounts.tests.factories import StaffFactory, SuperuserFactory, UserFactory
from catalog.tests.factories import ProductFactory
from orders.models import CancellationSource, Order, OrderStatus, OrderStatusChange
from orders.services import (
    MAX_STATUS_REASON_LENGTH,
    PICKUP_HANDOVER_REASON,
    PickupOutcome,
    StaleStatus,
    TransitionRefused,
    change_status,
    check_pickup_code,
    confirm_handover,
)
from orders.tests.factories import OrderFactory, OrderLineFactory
from orders.transitions import Actor, is_allowed
from stock.models import MovementKind, StockMovement

pytestmark = pytest.mark.django_db

S = OrderStatus
INTERNAL = "Till miscount, see the incident log #42"


def override(order, new_status, *, user=None, reason=INTERNAL, customer_message=""):
    return change_status(
        order,
        new_status,
        actor=Actor.OVERRIDE,
        user=user or SuperuserFactory(),
        reason=reason,
        customer_message=customer_message,
    )


def unchanged(order, status):
    order.refresh_from_db()
    return order.status == status and not OrderStatusChange.objects.filter(order=order).exists()


# --- Who may override -----------------------------------------------------------------


@pytest.mark.parametrize(
    "who",
    [
        pytest.param(lambda order: StaffFactory(), id="plain-staff"),
        pytest.param(lambda order: order.user, id="the-customer"),
        pytest.param(lambda order: UserFactory(), id="another-customer"),
        pytest.param(lambda order: SuperuserFactory(is_active=False), id="inactive-superuser"),
    ],
)
def test_only_an_active_superuser_can_override(who):
    order = OrderFactory(status=S.READY)
    with pytest.raises(TransitionRefused):
        override(order, S.PLACED, user=who(order))
    assert unchanged(order, S.READY)


@pytest.mark.parametrize("old", [S.PLACED, S.PREPARING, S.READY])
def test_nothing_reaches_picked_up_by_override(old):
    order = OrderFactory(status=old)
    assert not is_allowed(old, S.PICKED_UP, Actor.OVERRIDE)
    with pytest.raises(TransitionRefused):
        override(order, S.PICKED_UP)
    assert unchanged(order, old)


@pytest.mark.parametrize("status", [S.PLACED, S.PREPARING, S.READY, S.PICKED_UP])
def test_an_override_to_the_same_status_is_refused(status):
    order = OrderFactory(status=status)
    with pytest.raises(TransitionRefused):
        override(order, status)
    assert unchanged(order, status)


def test_a_stale_override_is_refused():
    order = OrderFactory(status=S.PREPARING)
    seen = Order.objects.get(pk=order.pk)
    change_status(order, S.READY, actor=Actor.STAFF, user=StaffFactory())
    with pytest.raises(StaleStatus) as stale:
        override(seen, S.PLACED)
    assert stale.value.current == S.READY
    assert Order.objects.get(pk=order.pk).status == S.READY


# --- Reasons ---------------------------------------------------------------------------


@pytest.mark.parametrize("reason", ["", "   "])
def test_an_override_needs_a_reason(reason):
    order = OrderFactory(status=S.READY)
    with pytest.raises(ValueError, match="needs a reason"):
        override(order, S.PLACED, reason=reason)
    assert unchanged(order, S.READY)


def test_the_reason_is_trimmed_and_capped():
    order = OrderFactory(status=S.READY)
    with pytest.raises(ValueError, match="longer than"):
        override(order, S.PLACED, reason="x" * (MAX_STATUS_REASON_LENGTH + 1))
    assert unchanged(order, S.READY)
    change = override(order, S.PLACED, reason="  Wrong order marked  ")
    assert change.reason == "Wrong order marked"


def test_the_history_row_records_who_when_old_new_reason_and_override():
    owner = SuperuserFactory()
    order = OrderFactory(status=S.PICKED_UP)
    change = override(order, S.READY, user=owner)
    row = OrderStatusChange.objects.get(order=order)
    assert row == change
    assert (row.old_status, row.new_status, row.changed_by, row.reason, row.is_override) == (
        S.PICKED_UP,
        S.READY,
        owner,
        INTERNAL,
        True,
    )
    assert row.changed_at is not None


def test_ordinary_moves_are_never_marked_as_overrides():
    order = OrderFactory(status=S.PLACED)
    change = change_status(order, S.PREPARING, actor=Actor.STAFF, user=StaffFactory())
    assert change.is_override is False


# --- What the customer sees -------------------------------------------------------------


def test_an_override_cancel_never_shows_the_internal_reason_to_the_customer():
    order = OrderFactory(status=S.READY)
    override(order, S.CANCELLED)
    order.refresh_from_db()
    assert order.cancellation_source == CancellationSource.STORE
    assert order.cancellation_reason == ""
    assert order.cancellation_display == "Cancelled by store"
    # The internal reason is kept, for staff, in the history.
    assert OrderStatusChange.objects.get(order=order).reason == INTERNAL


def test_an_override_cancel_can_carry_a_message_for_the_customer():
    order = OrderFactory(status=S.PICKED_UP)
    override(order, S.CANCELLED, customer_message="  Refunded at the counter.  ")
    order.refresh_from_db()
    assert order.cancellation_display == "Cancelled by store: Refunded at the counter."
    assert OrderStatusChange.objects.get(order=order).reason == INTERNAL


@pytest.mark.parametrize("target", [S.PLACED, S.PREPARING, S.READY])
def test_a_customer_message_is_refused_unless_cancelling(target):
    order = OrderFactory(status=S.PICKED_UP)
    with pytest.raises(ValueError, match="only sent"):
        override(order, target, customer_message="Hello")
    assert unchanged(order, S.PICKED_UP)


def test_a_customer_message_is_refused_for_other_actors():
    order = OrderFactory(status=S.READY)
    with pytest.raises(ValueError, match="only sent"):
        change_status(
            order,
            S.CANCELLED,
            actor=Actor.STAFF,
            user=StaffFactory(),
            reason="Damaged",
            customer_message="Hello",
        )
    assert unchanged(order, S.READY)


def test_a_long_customer_message_is_refused():
    order = OrderFactory(status=S.READY)
    with pytest.raises(ValueError, match="message to the customer"):
        override(order, S.CANCELLED, customer_message="x" * (MAX_STATUS_REASON_LENGTH + 1))
    assert unchanged(order, S.READY)


# --- The pickup code after an override out of Picked Up --------------------------------


def handed_over_order(code="K7F29Q"):
    staff = StaffFactory()
    order = OrderFactory(status=S.READY, pickup_code=code)
    OrderLineFactory(order=order)
    confirm_handover(code, user=staff)
    order.refresh_from_db()
    return order, staff


@pytest.mark.parametrize("target", [S.PLACED, S.PREPARING, S.READY])
def test_leaving_picked_up_gives_a_new_pickup_code(target):
    order, staff = handed_over_order()
    handover = OrderStatusChange.objects.get(order=order)

    override(order, target)

    order.refresh_from_db()
    assert order.status == target
    assert order.pickup_code != "K7F29Q"
    # The code used at the counter no longer works for anything.
    assert check_pickup_code("K7F-29Q", user=staff).outcome == PickupOutcome.NOT_FOUND
    # The handover's record is kept exactly as it was.
    kept = OrderStatusChange.objects.get(pk=handover.pk)
    assert (kept.old_status, kept.new_status, kept.changed_by, kept.changed_at, kept.reason) == (
        S.READY,
        S.PICKED_UP,
        staff,
        handover.changed_at,
        PICKUP_HANDOVER_REASON,
    )
    assert OrderStatusChange.objects.filter(order=order).count() == 2


def test_the_new_code_must_be_checked_again_at_the_counter():
    order, staff = handed_over_order()
    override(order, S.READY)
    order.refresh_from_db()
    check = check_pickup_code(order.pickup_code_display, user=staff)
    assert check.outcome == PickupOutcome.READY
    assert check.order == order
    confirm_handover(order.pickup_code, user=staff)
    assert Order.objects.get(pk=order.pk).status == S.PICKED_UP


def test_an_override_cancel_from_picked_up_keeps_the_code_unusable():
    order, staff = handed_over_order()
    override(order, S.CANCELLED)
    order.refresh_from_db()
    assert order.pickup_code == "K7F29Q"  # unchanged, and refused as cancelled
    assert check_pickup_code("K7F29Q", user=staff).outcome == PickupOutcome.CANCELLED


@pytest.mark.parametrize(("old", "new"), [(S.READY, S.PLACED), (S.PLACED, S.READY)])
def test_other_overrides_keep_the_pickup_code(old, new):
    order = OrderFactory(status=old, pickup_code="K7F29Q")
    override(order, new)
    assert Order.objects.get(pk=order.pk).pickup_code == "K7F29Q"


def test_a_new_code_rolls_back_with_the_override():
    order, _staff = handed_over_order()
    with pytest.raises(RuntimeError), transaction.atomic():
        override(order, S.READY)
        raise RuntimeError("outer failure")
    order = Order.objects.get(pk=order.pk)
    assert (order.status, order.pickup_code) == (S.PICKED_UP, "K7F29Q")


# --- The Ready email -------------------------------------------------------------------


@pytest.mark.parametrize("old", [S.PLACED, S.PREPARING, S.PICKED_UP])
def test_an_override_into_ready_emails_the_customer_after_commit(
    old, mailoutbox, django_capture_on_commit_callbacks
):
    order = OrderFactory(status=old)
    OrderLineFactory(order=order)
    with django_capture_on_commit_callbacks(execute=True) as callbacks:
        override(order, S.READY)
        assert mailoutbox == []  # nothing before the commit
    assert len(callbacks) == 1
    assert len(mailoutbox) == 1
    order.refresh_from_db()
    message = mailoutbox[0]
    text = message.subject + message.body
    assert order.order_number in text
    for code in (order.pickup_code, order.pickup_code_display):
        assert code not in text


def test_no_email_when_an_override_into_ready_rolls_back(mailoutbox):
    order = OrderFactory(status=S.PLACED)
    with pytest.raises(RuntimeError), transaction.atomic():
        override(order, S.READY)
        raise RuntimeError("outer failure")
    assert mailoutbox == []


# --- Stock -----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("old", "new"),
    [(S.PICKED_UP, S.READY), (S.READY, S.PLACED), (S.PLACED, S.PREPARING), (S.PLACED, S.READY)],
)
def test_only_an_override_into_cancelled_moves_stock(old, new):
    product = ProductFactory(stock=5)
    order = OrderFactory(status=old)
    OrderLineFactory(order=order, product=product, quantity=2)
    override(order, new)
    product.refresh_from_db()
    assert product.stock == 5
    assert not StockMovement.objects.filter(order=order).exists()


@pytest.mark.parametrize("old", [S.PLACED, S.PREPARING, S.READY, S.PICKED_UP])
def test_an_override_cancel_restores_every_line(old):
    first, second = ProductFactory(stock=1), ProductFactory(stock=0)
    owner = SuperuserFactory()
    order = OrderFactory(status=old)
    OrderLineFactory(order=order, product=first, quantity=2)
    OrderLineFactory(order=order, product=second, quantity=3)
    override(order, S.CANCELLED, user=owner)
    first.refresh_from_db()
    second.refresh_from_db()
    assert (first.stock, second.stock) == (3, 3)
    moves = StockMovement.objects.filter(order=order, kind=MovementKind.CANCEL)
    assert sorted((m.product_id, m.change, m.user_id) for m in moves) == sorted(
        [(first.pk, 2, owner.pk), (second.pk, 3, owner.pk)]
    )
