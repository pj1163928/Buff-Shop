"""The transition table: every allowed status move, and who may make it.

This is the single source of the rules. Nothing else in the app decides
whether an order may move from one status to another; it asks ``is_allowed()``.
Every move is carried out by ``orders.services.change_status()``.
"""

from enum import StrEnum

from .models import OrderStatus


class Actor(StrEnum):
    """Who is moving an order."""

    CUSTOMER = "customer"
    STAFF = "staff"
    # The pickup verification page (Phase 10): the only route to Picked Up.
    PICKUP = "pickup"
    # The superuser correcting a mistake (Phase 17): logged as an override.
    OVERRIDE = "override"


_S = OrderStatus

# (from status, to status) → the actors allowed to make that move. A move that
# isn't listed is refused for everyone. Picked Up and Cancelled are final in the
# normal flow: only the superuser override leaves Picked Up, and nothing leaves
# Cancelled.
_NORMAL: dict[tuple[OrderStatus, OrderStatus], frozenset[Actor]] = {
    # Staff move an order forward one step...
    (_S.PLACED, _S.PREPARING): frozenset({Actor.STAFF}),
    (_S.PREPARING, _S.READY): frozenset({Actor.STAFF}),
    # ...or undo one step.
    (_S.READY, _S.PREPARING): frozenset({Actor.STAFF}),
    (_S.PREPARING, _S.PLACED): frozenset({Actor.STAFF}),
    # Handover: only a matching pickup code on the verification page.
    (_S.READY, _S.PICKED_UP): frozenset({Actor.PICKUP}),
    # Customers cancel only while the order is Placed; staff any time before pickup.
    (_S.PLACED, _S.CANCELLED): frozenset({Actor.CUSTOMER, Actor.STAFF}),
    (_S.PREPARING, _S.CANCELLED): frozenset({Actor.STAFF}),
    (_S.READY, _S.CANCELLED): frozenset({Actor.STAFF}),
}

# The superuser override (Phase 17): from any status except Cancelled (its stock
# is already back, so reviving it would count it twice) to any other status
# except Picked Up (reached only through pickup verification).
_OVERRIDE_FROM = (_S.PLACED, _S.PREPARING, _S.READY, _S.PICKED_UP)
_OVERRIDE_TO = (_S.PLACED, _S.PREPARING, _S.READY, _S.CANCELLED)

TRANSITIONS: dict[tuple[OrderStatus, OrderStatus], frozenset[Actor]] = {
    move: _NORMAL.get(move, frozenset())
    | ({Actor.OVERRIDE} if move[0] in _OVERRIDE_FROM and move[1] in _OVERRIDE_TO else set())
    for move in (*_NORMAL, *((old, new) for old in _OVERRIDE_FROM for new in _OVERRIDE_TO))
    if move[0] != move[1]
}


def is_allowed(old: OrderStatus, new: OrderStatus, actor: Actor) -> bool:
    """Whether ``actor`` may move an order from ``old`` to ``new``."""
    return actor in TRANSITIONS.get((OrderStatus(old), OrderStatus(new)), frozenset())


# The normal forward flow, in order. It only says which way is "forward";
# whether a step is allowed, and for whom, is still decided by TRANSITIONS.
FLOW: tuple[OrderStatus, ...] = (_S.PLACED, _S.PREPARING, _S.READY, _S.PICKED_UP)


def next_step(status: OrderStatus, actor: Actor) -> OrderStatus | None:
    """The status one step forward from ``status`` that ``actor`` may move to, if any.

    For staff that is Placed → Preparing → Ready for Pick Up. It is None from
    Ready (only pickup verification reaches Picked Up), and from Picked Up or
    Cancelled.
    """
    return _neighbour(status, actor, +1)


def previous_step(status: OrderStatus, actor: Actor) -> OrderStatus | None:
    """The status one step back from ``status`` that ``actor`` may undo to, if any.

    For staff: Ready → Preparing and Preparing → Placed. None otherwise.
    """
    return _neighbour(status, actor, -1)


def _neighbour(status: OrderStatus, actor: Actor, direction: int) -> OrderStatus | None:
    status = OrderStatus(status)
    if status not in FLOW:
        return None
    index = FLOW.index(status) + direction
    if not 0 <= index < len(FLOW):
        return None
    candidate = FLOW[index]
    return candidate if is_allowed(status, candidate, actor) else None
