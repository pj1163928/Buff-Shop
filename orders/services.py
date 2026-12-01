"""Order workflows.

* ``place_order()`` turns a customer's cart into an order. It is the only way in.
* ``change_status()`` moves an order to another status. It is the only way to.
"""

import uuid
from dataclasses import dataclass
from functools import partial

from django.db import transaction
from django.utils import timezone

from accounts.models import User
from cart.models import CartLine
from catalog.models import Product
from stock.models import MovementKind
from stock.services import InsufficientStock, change_stock

from . import codes
from .emails import send_ready_email
from .models import (
    CancellationSource,
    Order,
    OrderLine,
    OrderNumberSequence,
    OrderStatus,
    OrderStatusChange,
    format_order_number,
)
from .transitions import Actor, is_allowed

# A collision is about a one-in-a-million event while there are a thousand
# orders, so a handful of draws is plenty; running out means something is broken.
MAX_PICKUP_CODE_DRAWS = 10


def _unused_pickup_code() -> str:
    """A fresh random pickup code that no order has, ever.

    Call it inside the checkout transaction: in IMMEDIATE mode that holds
    SQLite's write lock, so no other order can take the code between this check
    and the insert. The unique constraint on the code is the second safeguard.
    """
    for _ in range(MAX_PICKUP_CODE_DRAWS):
        code = codes.new_pickup_code()
        if not Order.objects.filter(pickup_code=code).exists():
            return code
    raise RuntimeError(f"No unused pickup code after {MAX_PICKUP_CODE_DRAWS} draws.")


class EmptyCart(Exception):
    """The cart has no active items, so there is nothing to order."""


@dataclass(frozen=True)
class ShortItem:
    """A cart line the shop can't fill: how many were wanted and how many there are."""

    product: Product
    requested: int
    available: int

    @property
    def message(self) -> str:
        if self.available == 0:
            return f"{self.product.title} is out of stock."
        return f"{self.product.title}: you asked for {self.requested}, only {self.available} left."


class CheckoutRefused(Exception):
    """At least one item is short, so nothing was ordered and nothing changed."""

    def __init__(self, short_items: list[ShortItem]):
        self.short_items = short_items
        super().__init__("Not enough stock for: " + ", ".join(i.product.title for i in short_items))


class StaleSubmission(Exception):
    """The form's token belongs to someone else's order, so it can't be used."""


@dataclass(frozen=True)
class PlacedOrder:
    """The order a submission made, or found: ``created`` is False for a repeat."""

    order: Order
    created: bool


def place_order(user: User, *, submission_token: uuid.UUID) -> PlacedOrder:
    """Order everything active in ``user``'s cart, to pay at pickup.

    All in one transaction (which holds SQLite's write lock in IMMEDIATE mode):

    1. A ``submission_token`` that already made an order returns that order
       (``created=False``): a double click or resent form never orders twice.
    2. The order gets the next order number for this year and an unused,
       random pickup code.
    3. Every active cart line is deducted through ``change_stock()`` (one
       checkout movement per line, linked to the order) and saved as an order
       line with a snapshot of the product's name and current price. A short
       line is noted and the rest are still tried.
    4. If any line was short, everything above is rolled back and
       ``CheckoutRefused`` names every short item. The cart is untouched.
    5. Otherwise the ordered lines leave the cart. Hidden lines for
       discontinued products stay, as the cart keeps them.

    Args:
        user: the customer placing the order.
        submission_token: the one-time token from the Place Order form.

    Returns:
        A ``PlacedOrder``: the order, and whether this call created it.

    Raises:
        CheckoutRefused: at least one item is short. Nothing changed.
        EmptyCart: there are no active items to order. Nothing changed.
        StaleSubmission: the token belongs to another user's order.
    """
    with transaction.atomic():
        # IMMEDIATE mode: this transaction holds SQLite's write lock from here on,
        # so a simultaneous repeat waits, then finds the order made by the first.
        existing = Order.objects.filter(submission_token=submission_token).first()
        if existing is not None:
            if existing.user_id != user.pk:
                raise StaleSubmission
            return PlacedOrder(existing, created=False)

        lines = CartLine.objects.for_user(user).contents().lines
        if not lines:
            raise EmptyCart
        placed_at = timezone.now()
        year = timezone.localtime(placed_at).year
        order = Order.objects.create(
            order_number=format_order_number(year, OrderNumberSequence.next_number(year)),
            user=user,
            pickup_code=_unused_pickup_code(),
            placed_at=placed_at,
            submission_token=submission_token,
        )
        short_items: list[ShortItem] = []
        for line in lines:
            product = line.product
            try:
                change_stock(
                    product, -line.quantity, kind=MovementKind.CHECKOUT, user=user, order=order
                )
            except InsufficientStock as refused:
                # change_stock() wrote nothing for this line. Keep going, so the
                # customer hears about every short item at once.
                short_items.append(ShortItem(product, line.quantity, refused.available))
                continue
            OrderLine.objects.create(
                order=order,
                product=product,
                product_name=product.title,
                unit_price=product.price,
                quantity=line.quantity,
            )
        if short_items:
            # Leaving the atomic block with an exception rolls back the order,
            # its number, its lines and every deduction made above.
            raise CheckoutRefused(short_items)
        CartLine.objects.filter(pk__in=[line.pk for line in lines]).delete()
    return PlacedOrder(order, created=True)


# The history reason for a customer cancel. Customers are never asked for one.
CUSTOMER_CANCEL_REASON = "Cancelled by customer"


class TransitionRefused(Exception):
    """The move isn't allowed (by the transition table, or for this user). Nothing changed."""


class StaleStatus(TransitionRefused):
    """The order's status changed since it was loaded, so the move wasn't made.

    ``current`` is the order's status in the database at that moment.
    """

    def __init__(self, order: Order, current: OrderStatus):
        self.order = order
        self.current = current
        super().__init__(f"Order {order} has changed: it is now {current.label}.")


MAX_STATUS_REASON_LENGTH = 200


def _check_actor(order: Order, actor: Actor, user: User) -> None:
    """Refuse a user who isn't the actor they claim to be (a backstop to the views)."""
    if actor == Actor.CUSTOMER and user.pk != order.user_id:
        raise TransitionRefused(
            f"Only the customer who placed order {order} can act as its customer."
        )
    if actor == Actor.STAFF and not (user.is_active and user.is_staff):
        raise TransitionRefused("Only active staff can act as staff.")


def change_status(
    order: Order,
    new_status: OrderStatus,
    *,
    actor: Actor,
    user: User,
    reason: str = "",
) -> OrderStatusChange:
    """Move ``order`` to ``new_status``, as ``actor``. The one way to change an order's status.

    The move must be in the transition table (``orders.transitions``) for
    ``actor``. ``order.status`` is the status the caller saw; the move is made
    from that status only. All in one transaction (which holds SQLite's write
    lock in IMMEDIATE mode):

    1. One conditional UPDATE: "set the new status WHERE the status is still
       the one the caller saw". If the order changed in the meantime, nothing
       is changed and ``StaleStatus`` says what it is now. So two people acting
       on the same order at once can't both succeed.
    2. Exactly one ``OrderStatusChange`` row: who, when, old, new and reason.
    3. A move into Cancelled also records who cancelled it (customer or store)
       on the order and puts every line's units back through ``change_stock()``
       (one cancel movement per line, linked to the order).
    4. A move into Ready for Pick Up emails the customer (``orders.emails``)
       once the transaction is saved: the order number, never the pickup code.

    Args:
        order: the order to move. Its status, and its cancellation details on
            a cancel, are updated on success.
        new_status: where it should go.
        actor: who is asking. ``Actor.PICKUP`` is always refused here: Picked
            Up is reached only through pickup verification.
        user: the person making the change. For ``Actor.CUSTOMER`` it must be
            the order's customer; for ``Actor.STAFF``, an active staff member.
        reason: why, trimmed, at most 200 characters. Required for a staff
            cancel (the customer sees it). A customer cancel is always
            recorded as "Cancelled by customer", whatever is passed.

    Returns:
        The new ``OrderStatusChange``.

    Raises:
        StaleStatus: the order isn't in the status the caller saw any more.
            Nothing changed. (A subclass of ``TransitionRefused``.)
        TransitionRefused: the table doesn't allow this move for ``actor``, or
            ``user`` isn't that actor. Nothing changed.
        ValueError: the reason is too long, or missing from a staff cancel.
            Nothing changed.
    """
    old_status = OrderStatus(order.status)
    new_status = OrderStatus(new_status)
    actor = Actor(actor)
    reason = reason.strip()
    if actor == Actor.PICKUP:
        # The handover has its own route, which checks the pickup code first.
        raise TransitionRefused("Picked Up is reached only through pickup verification.")
    if not is_allowed(old_status, new_status, actor):
        raise TransitionRefused(
            f"{actor} can't move order {order} from {old_status.label} to {new_status.label}."
        )
    _check_actor(order, actor, user)
    if actor == Actor.CUSTOMER and new_status == OrderStatus.CANCELLED:
        reason = CUSTOMER_CANCEL_REASON  # customers aren't asked for a reason
    if actor == Actor.STAFF and new_status == OrderStatus.CANCELLED and not reason:
        # The customer is shown the store's reason, so it can't be left out.
        raise ValueError("A staff cancel needs a reason, which the customer will see.")
    if len(reason) > MAX_STATUS_REASON_LENGTH:
        raise ValueError(f"The reason can't be longer than {MAX_STATUS_REASON_LENGTH} characters.")

    fields = {"status": new_status}
    if new_status == OrderStatus.CANCELLED:
        # Saved in the same UPDATE as the status: the database requires a
        # cancelled order to say who cancelled it.
        if actor == Actor.CUSTOMER:
            fields |= {"cancellation_source": CancellationSource.CUSTOMER}
        else:
            fields |= {"cancellation_source": CancellationSource.STORE}
            fields |= {"cancellation_reason": reason}

    with transaction.atomic():
        # The conditional UPDATE: it applies only if the order is still in the
        # status the caller saw, so two people acting at once can't both succeed.
        updated = Order.objects.filter(pk=order.pk, status=old_status).update(**fields)
        if updated != 1:
            current = Order.objects.values_list("status", flat=True).get(pk=order.pk)
            raise StaleStatus(order, OrderStatus(current))
        # If this insert fails, the status UPDATE above rolls back with it.
        change = OrderStatusChange.objects.create(
            order=order,
            old_status=old_status,
            new_status=new_status,
            changed_by=user,
            changed_at=timezone.now(),
            reason=reason,
        )
        if new_status == OrderStatus.CANCELLED:
            # Every cancel puts its units back, through the one stock helper, in
            # this same transaction. The conditional UPDATE above lets only one
            # cancel succeed, so stock is restored once.
            for line in order.lines.select_related("product"):
                change_stock(
                    line.product, line.quantity, kind=MovementKind.CANCEL, user=user, order=order
                )
        if new_status == OrderStatus.READY:
            # Sent only once this transaction is saved, and dropped if it rolls
            # back. robust: a failure there can never reach the caller.
            transaction.on_commit(partial(send_ready_email, order), robust=True)
    for name, value in fields.items():
        setattr(order, name, value)
    return change
