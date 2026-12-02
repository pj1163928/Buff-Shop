"""The three order-status rules built test-first (Phase 7 TDD)."""

import itertools
import uuid

import pytest
from django.utils import timezone

from accounts.tests.factories import StaffFactory, SuperuserFactory, UserFactory
from cart.tests.factories import CartFactory, CartLineFactory
from catalog.tests.factories import ProductFactory
from orders.models import OrderStatus, OrderStatusChange
from orders.services import TransitionRefused, change_status, place_order
from orders.tests.factories import OrderFactory
from orders.transitions import Actor, is_allowed
from stock.models import MovementKind, StockMovement

pytestmark = pytest.mark.django_db

S = OrderStatus

# The moves the PRD agreed (Implementation Decisions › Orders), written out here
# independently of orders.transitions, so the test can catch a wrong table.
AGREED_MOVES = {
    # staff forward
    (S.PLACED, S.PREPARING, Actor.STAFF),
    (S.PREPARING, S.READY, Actor.STAFF),
    # staff one-step undo
    (S.READY, S.PREPARING, Actor.STAFF),
    (S.PREPARING, S.PLACED, Actor.STAFF),
    # handover, only through pickup verification
    (S.READY, S.PICKED_UP, Actor.PICKUP),
    # customer cancel, only from Placed
    (S.PLACED, S.CANCELLED, Actor.CUSTOMER),
    # staff cancel, any time before Picked Up
    (S.PLACED, S.CANCELLED, Actor.STAFF),
    (S.PREPARING, S.CANCELLED, Actor.STAFF),
    (S.READY, S.CANCELLED, Actor.STAFF),
    # superuser override (Phase 17): any status except out of Cancelled, and never
    # into Picked Up (reached only through pickup verification)
    *(
        (old, new, Actor.OVERRIDE)
        for old in (S.PLACED, S.PREPARING, S.READY, S.PICKED_UP)
        for new in (S.PLACED, S.PREPARING, S.READY, S.CANCELLED)
        if old != new
    ),
}

EVERY_COMBINATION = list(itertools.product(OrderStatus, OrderStatus, Actor))


@pytest.mark.parametrize(
    ("old", "new", "actor"),
    EVERY_COMBINATION,
    ids=[f"{old.value}-to-{new.value}-by-{actor}" for old, new, actor in EVERY_COMBINATION],
)
def test_transition_table(old, new, actor):
    """Exactly the agreed moves are allowed, each for its own actor; all others are refused.

    Picked Up is in the table for pickup verification only, and no ordinary
    status change can reach it, whoever asks.
    """
    agreed = (old, new, actor) in AGREED_MOVES
    assert is_allowed(old, new, actor) is agreed

    order = OrderFactory(status=old)
    if actor == Actor.CUSTOMER:
        user = order.user
    else:
        user = SuperuserFactory() if actor == Actor.OVERRIDE else StaffFactory()
    try:
        change_status(order, new, actor=actor, user=user, reason="Table test")
        outcome = "moved"
    except TransitionRefused:
        outcome = "refused"

    # change_status() is the ordinary route: it never makes the pickup move.
    should_move = agreed and actor != Actor.PICKUP
    order.refresh_from_db()
    assert outcome == ("moved" if should_move else "refused")
    assert order.status == (new if should_move else old)


def test_status_change_writes_history():
    """A customer cancel leaves exactly one history row: who, when, Placed → Cancelled, and why."""
    customer = UserFactory()
    order = OrderFactory(user=customer)
    before = timezone.now()

    change_status(order, OrderStatus.CANCELLED, actor=Actor.CUSTOMER, user=customer)

    after = timezone.now()
    rows = list(OrderStatusChange.objects.filter(order=order))
    assert len(rows) == 1
    row = rows[0]
    assert row.changed_by == customer
    assert before <= row.changed_at <= after
    assert (row.old_status, row.new_status) == (OrderStatus.PLACED, OrderStatus.CANCELLED)
    assert row.reason == "Cancelled by customer"
    assert row.is_override is False


def test_customer_cancel_restores_stock():
    """Cancelling puts the order's units back on the shelf, with one cancel movement."""
    customer = UserFactory()
    hoodie = ProductFactory(title="Buff Hoodie", stock=5)
    CartLineFactory(cart=CartFactory(user=customer), product=hoodie, quantity=2)
    order = place_order(customer, submission_token=uuid.uuid4()).order
    hoodie.refresh_from_db()
    assert hoodie.stock == 3  # checkout took 2

    change_status(order, OrderStatus.CANCELLED, actor=Actor.CUSTOMER, user=customer)

    hoodie.refresh_from_db()
    assert hoodie.stock == 5
    cancels = list(StockMovement.objects.filter(kind=MovementKind.CANCEL))
    assert len(cancels) == 1
    movement = cancels[0]
    assert (movement.product, movement.order) == (hoodie, order)
    assert (movement.change, movement.resulting_stock) == (2, 5)
    assert movement.user == customer
