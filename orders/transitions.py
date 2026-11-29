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


_S = OrderStatus

# (from status, to status) → the actors allowed to make that move. A move that
# isn't listed is refused for everyone. Picked Up and Cancelled are final: no
# move leaves them (only the superuser override, Phase 17, can).
TRANSITIONS: dict[tuple[OrderStatus, OrderStatus], frozenset[Actor]] = {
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


def is_allowed(old: OrderStatus, new: OrderStatus, actor: Actor) -> bool:
    """Whether ``actor`` may move an order from ``old`` to ``new``."""
    return actor in TRANSITIONS.get((OrderStatus(old), OrderStatus(new)), frozenset())
