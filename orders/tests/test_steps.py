"""``next_step()`` and ``previous_step()``: the advance and undo buttons' targets."""

import pytest

from orders.models import OrderStatus
from orders.transitions import Actor, is_allowed, next_step, previous_step

S = OrderStatus


@pytest.mark.parametrize(
    ("status", "forward", "back"),
    [
        (S.PLACED, S.PREPARING, None),
        (S.PREPARING, S.READY, S.PLACED),
        (S.READY, None, S.PREPARING),  # Picked Up only through pickup verification
        (S.PICKED_UP, None, None),
        (S.CANCELLED, None, None),
    ],
)
def test_staff_steps(status, forward, back):
    assert next_step(status, Actor.STAFF) == forward
    assert previous_step(status, Actor.STAFF) == back


def test_customers_have_no_steps():
    for status in OrderStatus:
        assert next_step(status, Actor.CUSTOMER) is None
        assert previous_step(status, Actor.CUSTOMER) is None


def test_pickup_steps_forward_only_from_ready():
    assert [s for s in OrderStatus if next_step(s, Actor.PICKUP)] == [S.READY]
    assert next_step(S.READY, Actor.PICKUP) == S.PICKED_UP
    assert all(previous_step(s, Actor.PICKUP) is None for s in OrderStatus)


@pytest.mark.parametrize("actor", list(Actor))
@pytest.mark.parametrize("status", list(OrderStatus))
def test_every_step_is_a_move_the_table_allows(status, actor):
    for step in (next_step(status, actor), previous_step(status, actor)):
        assert step is None or is_allowed(status, step, actor)


def test_steps_accept_plain_strings_from_the_database():
    assert next_step("placed", Actor.STAFF) == S.PREPARING
