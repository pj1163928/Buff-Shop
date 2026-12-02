"""Order workflows.

* ``place_order()`` turns a customer's cart into an order. It is the only way in.
* ``change_status()`` moves an order to another status. It is the only way to,
  except for Picked Up.
* ``check_pickup_code()`` and ``confirm_handover()`` are pickup verification:
  ``confirm_handover()`` is the only way an order reaches Picked Up.
"""

import logging
import uuid
from dataclasses import dataclass
from datetime import timedelta
from enum import StrEnum
from functools import partial
from math import ceil

from django.db import transaction
from django.utils import timezone
from django.views.decorators.debug import sensitive_variables

from accounts.models import User
from cart.models import CartLine
from catalog.models import Product
from stock.models import MovementKind
from stock.services import InsufficientStock, change_stock

from . import codes
from .emails import send_ready_email
from .models import (
    OPEN_STATUSES,
    CancellationSource,
    Order,
    OrderLine,
    OrderNumberSequence,
    OrderStatus,
    OrderStatusChange,
    PickupFailure,
    format_order_number,
)
from .transitions import Actor, is_allowed

logger = logging.getLogger(__name__)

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
    if actor == Actor.OVERRIDE and not (user.is_active and user.is_superuser):
        raise TransitionRefused("Only the superuser can override an order's status.")


def change_status(
    order: Order,
    new_status: OrderStatus,
    *,
    actor: Actor,
    user: User,
    reason: str = "",
    customer_message: str = "",
) -> OrderStatusChange:
    """Move ``order`` to ``new_status``, as ``actor``. The one way to change an order's status.

    The move must be in the transition table (``orders.transitions``) for
    ``actor``. ``order.status`` is the status the caller saw; the move is made
    from that status only. All in one transaction (which holds SQLite's write
    lock in IMMEDIATE mode; ``select_for_update()`` is never used, as SQLite
    ignores it):

    1. One conditional UPDATE: "set the new status WHERE the status is still
       the one the caller saw". If the order changed in the meantime, nothing
       is changed and ``StaleStatus`` says what it is now. So two people acting
       on the same order at once can't both succeed.
    2. Exactly one ``OrderStatusChange`` row: who, when, old, new and reason,
       marked ``is_override`` for a superuser override.
    3. A move into Cancelled also records who cancelled it (customer or store)
       on the order and puts every line's units back through ``change_stock()``
       (one cancel movement per line, linked to the order).
    4. A move into Ready for Pick Up emails the customer (``orders.emails``)
       once the transaction is saved: the order number, never the pickup code.
    5. An override out of Picked Up into an open status gives the order a new,
       unused pickup code, so the code already used at the counter can never
       work again. The handover's history row is never changed.

    Args:
        order: the order to move. Its status, and its cancellation details on
            a cancel (and its pickup code after step 5), are updated on success.
        new_status: where it should go.
        actor: who is asking. ``Actor.PICKUP`` is always refused here: Picked
            Up is reached only through pickup verification.
        user: the person making the change. For ``Actor.CUSTOMER`` it must be
            the order's customer; for ``Actor.STAFF``, an active staff member;
            for ``Actor.OVERRIDE``, an active superuser.
        reason: why, trimmed, at most 200 characters, saved in the history.
            Required for a staff cancel (the customer sees it) and for an
            override (staff only: the customer never sees an override's
            reason). A customer cancel is always recorded as "Cancelled by
            customer", whatever is passed.
        customer_message: an override into Cancelled only, optional: what the
            customer sees after "Cancelled by store: ". Blank, they see
            "Cancelled by store". Trimmed, at most 200 characters.

    Returns:
        The new ``OrderStatusChange``.

    Raises:
        StaleStatus: the order isn't in the status the caller saw any more.
            Nothing changed. (A subclass of ``TransitionRefused``.)
        TransitionRefused: the table doesn't allow this move for ``actor``, or
            ``user`` isn't that actor. Nothing changed.
        ValueError: the reason is too long, or missing from a staff cancel or
            an override; or a customer message is too long or given for any
            move but an override into Cancelled. Nothing changed.
    """
    old_status = OrderStatus(order.status)
    new_status = OrderStatus(new_status)
    actor = Actor(actor)
    reason = reason.strip()
    customer_message = customer_message.strip()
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
    if actor == Actor.OVERRIDE and not reason:
        raise ValueError("An override needs a reason, which is kept in the order's history.")
    if len(reason) > MAX_STATUS_REASON_LENGTH:
        raise ValueError(f"The reason can't be longer than {MAX_STATUS_REASON_LENGTH} characters.")
    if customer_message and not (actor == Actor.OVERRIDE and new_status == OrderStatus.CANCELLED):
        raise ValueError("A message to the customer is only sent with an override into Cancelled.")
    if len(customer_message) > MAX_STATUS_REASON_LENGTH:
        raise ValueError(
            f"The message to the customer can't be longer than {MAX_STATUS_REASON_LENGTH} "
            "characters."
        )

    fields = {"status": new_status}
    if new_status == OrderStatus.CANCELLED:
        # Saved in the same UPDATE as the status: the database requires a
        # cancelled order to say who cancelled it.
        if actor == Actor.CUSTOMER:
            fields |= {"cancellation_source": CancellationSource.CUSTOMER}
        elif actor == Actor.OVERRIDE:
            # The override's reason stays in the history, for staff. The
            # customer sees only the message written for them, if any.
            fields |= {"cancellation_source": CancellationSource.STORE}
            fields |= {"cancellation_reason": customer_message}
        else:
            fields |= {"cancellation_source": CancellationSource.STORE}
            fields |= {"cancellation_reason": reason}

    with transaction.atomic():
        if old_status == OrderStatus.PICKED_UP and new_status in OPEN_STATUSES:
            # The old code was used at the counter: it must never hand anything
            # over again. Drawn inside the transaction (SQLite's write lock), so
            # no other order can take the new code first.
            fields |= {"pickup_code": _unused_pickup_code()}
        return _apply_status_change(
            order,
            old_status,
            new_status,
            user=user,
            reason=reason,
            fields=fields,
            is_override=actor == Actor.OVERRIDE,
        )


def _apply_status_change(
    order: Order,
    old_status: OrderStatus,
    new_status: OrderStatus,
    *,
    user: User,
    reason: str,
    fields: dict,
    is_override: bool = False,
) -> OrderStatusChange:
    """Write an already-checked move: the conditional UPDATE and its history row, together.

    Shared by ``change_status()`` and ``confirm_handover()``, which decide
    whether the move is allowed. Its own ``atomic()`` (a savepoint inside a
    caller's transaction) means the status UPDATE, the history row and any
    stock restore are saved together or not at all.
    """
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
            is_override=is_override,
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


# --- Pickup verification (FR-A2) -----------------------------------------------------
# The pickup code works like a password: it is never logged, never put in a
# URL, and hidden from exception reports (sensitive_variables). Log lines name
# the order number and the staff member's id, nothing else.

# Brute-force protection: this many failed checks or confirms by one staff
# member within the window pause their pickup checks until enough of those
# failures are older than the window. Paused attempts aren't counted, so the
# pause always ends on its own.
PICKUP_FAILURE_LIMIT = 10
PICKUP_FAILURE_WINDOW = timedelta(minutes=15)

# The history reason for a handover. It never contains the code.
PICKUP_HANDOVER_REASON = "Pickup code checked at handover"


class PickupOutcome(StrEnum):
    """What checking a typed pickup code found."""

    READY = "ready"  # matches an order that can be handed over now
    INVALID = "invalid"  # can't be a pickup code at all: refused before any lookup
    NOT_FOUND = "not_found"
    ALREADY_USED = "already_used"
    CANCELLED = "cancelled"
    NOT_READY = "not_ready"
    AMBIGUOUS = "ambiguous"  # matched more than one order: refused, never guessed
    RATE_LIMITED = "rate_limited"  # too many failures: nothing was looked up


# What staff are told, by outcome. Every rejection names the order at most by
# its number: never the customer, the items or the total.
_PICKUP_HEADINGS = {
    PickupOutcome.READY: "Ready to hand over",
    PickupOutcome.INVALID: "Not a valid pickup code",
    PickupOutcome.NOT_FOUND: "Not found",
    PickupOutcome.ALREADY_USED: "Already used",
    PickupOutcome.CANCELLED: "Cancelled",
    PickupOutcome.NOT_READY: "Not ready yet",
    PickupOutcome.AMBIGUOUS: "Can't be used",
    PickupOutcome.RATE_LIMITED: "Too many codes that didn't work",
}


@dataclass(frozen=True)
class PickupCheck:
    """The result of checking a typed code: the outcome, and the order it matched, if any.

    ``order`` is set for every outcome that matched exactly one order; only
    ``READY`` lets the page show the customer and items. ``retry_after`` is
    set when ``RATE_LIMITED``.
    """

    outcome: PickupOutcome
    order: Order | None = None
    retry_after: timedelta | None = None

    @property
    def ok(self) -> bool:
        """Whether the order can be handed over now."""
        return self.outcome == PickupOutcome.READY

    @property
    def heading(self) -> str:
        return _PICKUP_HEADINGS[self.outcome]

    @property
    def retry_minutes(self) -> int:
        """Whole minutes until checks resume, rounded up (at least 1)."""
        seconds = self.retry_after.total_seconds() if self.retry_after else 0
        return max(1, ceil(seconds / 60))

    @property
    def detail(self) -> str:
        """The sentence after the heading. Never contains the pickup code."""
        order = self.order
        match self.outcome:
            case PickupOutcome.READY:
                return f"Order {order} can be handed over."
            case PickupOutcome.INVALID:
                return (
                    "Codes contain 6 characters using permitted letters and digits 2–9. "
                    "The letters I and O are not used. Example: ABC-234."
                )
            case PickupOutcome.NOT_FOUND:
                return "No order has this pickup code. Check it with the customer and try again."
            case PickupOutcome.ALREADY_USED:
                return (
                    f"Order {order} has already been picked up, so this code can't be used again."
                )
            case PickupOutcome.CANCELLED:
                return f"Order {order} was cancelled, so its pickup code no longer works."
            case PickupOutcome.NOT_READY:
                return (
                    f"Order {order} is {order.get_status_display()}. "
                    "It can be handed over once it is Ready for Pick Up."
                )
            case PickupOutcome.AMBIGUOUS:
                return (
                    "This code matches more than one order, so nothing can be handed over "
                    "with it. Ask the shop owner to check the orders."
                )
            case PickupOutcome.RATE_LIMITED:
                minutes = self.retry_minutes
                return (
                    "To protect customers' orders from guessing, pickup checks are paused "
                    f"for you for {minutes} more minute{'s' if minutes != 1 else ''}. "
                    "Nothing was checked."
                )

    @property
    def message(self) -> str:
        """Heading and detail together, e.g. for a flash message."""
        return f"{self.heading}. {self.detail}"


_OUTCOME_BY_STATUS = {
    OrderStatus.READY: PickupOutcome.READY,
    OrderStatus.PICKED_UP: PickupOutcome.ALREADY_USED,
    OrderStatus.CANCELLED: PickupOutcome.CANCELLED,
    OrderStatus.PLACED: PickupOutcome.NOT_READY,
    OrderStatus.PREPARING: PickupOutcome.NOT_READY,
}


class HandoverRefused(Exception):
    """Confirm Handover was refused. ``check`` says why; nothing changed."""

    def __init__(self, check: PickupCheck):
        self.check = check
        super().__init__(check.message)


@sensitive_variables("code")
def _orders_with_pickup_code(code: str) -> list[Order]:
    """At most two orders with exactly this (normalised) code: two means something is wrong."""
    return list(Order.objects.filter(pickup_code=code).select_related("user")[:2])


@sensitive_variables("typed", "code")
def _look_up(typed: str) -> PickupCheck:
    """Validate a typed code, then find its order. Read-only.

    The raw input's length is checked before it is normalised, and the
    normalised code's length and characters before the database is asked.
    """
    if len(typed) > codes.MAX_TYPED_PICKUP_CODE_LENGTH:
        return PickupCheck(PickupOutcome.INVALID)
    code = codes.normalize_pickup_code(typed)
    if not codes.is_valid_pickup_code(code):
        return PickupCheck(PickupOutcome.INVALID)
    matches = _orders_with_pickup_code(code)
    if not matches:
        return PickupCheck(PickupOutcome.NOT_FOUND)
    if len(matches) > 1:
        # Impossible while the unique and format constraints hold. Fail safe:
        # hand nothing over, and tell someone (order numbers only, never the code).
        logger.error(
            "A pickup code matched more than one order (%s); nothing was handed over.",
            ", ".join(o.order_number for o in matches),
        )
        return PickupCheck(PickupOutcome.AMBIGUOUS)
    order = matches[0]
    return PickupCheck(_OUTCOME_BY_STATUS[OrderStatus(order.status)], order)


def _pause_check(user: User, now) -> PickupCheck | None:
    """Delete expired failures, then a RATE_LIMITED check if ``user`` is paused, else None.

    Call it inside a transaction (IMMEDIATE: SQLite's write lock), so the
    count and the failure recorded after it can't interleave with another
    request's: simultaneous attempts can't get past the limit together.
    """
    # Retention: a failure as old as the window has expired; it is never needed again.
    PickupFailure.objects.filter(failed_at__lte=now - PICKUP_FAILURE_WINDOW).delete()
    recent = list(
        PickupFailure.objects.filter(user=user)
        .order_by("failed_at")
        .values_list("failed_at", flat=True)
    )
    if len(recent) < PICKUP_FAILURE_LIMIT:
        return None
    # Checks resume when enough failures have aged out to drop below the limit.
    frees_up_at = recent[len(recent) - PICKUP_FAILURE_LIMIT] + PICKUP_FAILURE_WINDOW
    return PickupCheck(PickupOutcome.RATE_LIMITED, retry_after=frees_up_at - now)


def _record_failure(user: User, now) -> None:
    PickupFailure.objects.create(user=user, failed_at=now)
    count = PickupFailure.objects.filter(user=user).count()
    if count == PICKUP_FAILURE_LIMIT:
        logger.warning(
            "Pickup checks paused for staff user %s after %s failed codes in %s minutes.",
            user.pk,
            count,
            int(PICKUP_FAILURE_WINDOW.total_seconds() // 60),
        )


def _check_staff(user: User) -> None:
    if not (user.is_active and user.is_staff):
        raise TransitionRefused("Only active staff can check pickup codes.")


@sensitive_variables("typed")
def check_pickup_code(typed: str, *, user: User) -> PickupCheck:
    """Check a code typed (or scanned) at the counter. It never changes an order.

    Case, spaces and the hyphen are ignored. Input that can't be a pickup
    code (too long, wrong length, a character not in the alphabet) is refused
    before any order is looked up. A code matches only the one order that has
    it, and is accepted only while that order is Ready for Pick Up.

    Every result other than ``READY`` is a failure for ``user``: after
    ``PICKUP_FAILURE_LIMIT`` of them within ``PICKUP_FAILURE_WINDOW``, every
    check returns ``RATE_LIMITED`` (and looks nothing up) until enough of them
    are older than the window.

    Args:
        typed: the code as staff entered it, e.g. `` k7f-29q ``.
        user: the staff member checking it.

    Returns:
        A ``PickupCheck``: ``ok`` with the order if it can be handed over.

    Raises:
        TransitionRefused: ``user`` isn't active staff.
    """
    _check_staff(user)
    with transaction.atomic():
        now = timezone.now()
        paused = _pause_check(user, now)
        if paused:
            return paused
        check = _look_up(typed)
        if not check.ok:
            _record_failure(user, now)
    return check


@sensitive_variables("typed")
def confirm_handover(typed: str, *, user: User) -> OrderStatusChange:
    """Confirm Handover: check the code again, then move its order Ready → Picked Up.

    The only way an order reaches Picked Up. All in one transaction (which
    holds SQLite's write lock in IMMEDIATE mode): the same checks and pause as
    ``check_pickup_code()``, then the conditional UPDATE "Picked Up WHERE
    status is Ready" and exactly one history row naming ``user``, saved
    together or not at all. Stock is never touched: the units left the shelf
    at checkout. A second confirm, or a race lost to another staff member,
    is refused as "already used".

    Args:
        typed: the code as staff entered it, sent again with Confirm Handover.
        user: the staff member handing the order over.

    Returns:
        The new ``OrderStatusChange`` (Ready → Picked Up).

    Raises:
        HandoverRefused: the code doesn't match a Ready order now, or ``user``
            is paused. ``.check`` says why. Nothing changed (the failure is
            counted).
        TransitionRefused: ``user`` isn't active staff.
    """
    _check_staff(user)
    with transaction.atomic():
        now = timezone.now()
        check = _pause_check(user, now) or _look_up(typed)
        if check.ok:
            if not is_allowed(OrderStatus.READY, OrderStatus.PICKED_UP, Actor.PICKUP):
                raise TransitionRefused("The transition table doesn't allow handover.")
            try:
                return _apply_status_change(
                    check.order,
                    OrderStatus.READY,
                    OrderStatus.PICKED_UP,
                    user=user,
                    reason=PICKUP_HANDOVER_REASON,
                    fields={"status": OrderStatus.PICKED_UP},
                )
            except StaleStatus as stale:
                # The order moved between the lookup and the UPDATE.
                check = PickupCheck(_OUTCOME_BY_STATUS[stale.current], check.order)
        if check.outcome != PickupOutcome.RATE_LIMITED:
            _record_failure(user, now)
    # Raised after the transaction is saved, so the failure still counts.
    raise HandoverRefused(check)
