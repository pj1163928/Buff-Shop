"""Checkout: turning a customer's cart into an order. ``place_order()`` is the only way in."""

import uuid
from dataclasses import dataclass

from django.db import transaction
from django.utils import timezone

from accounts.models import User
from cart.models import CartLine
from catalog.models import Product
from stock.models import MovementKind
from stock.services import InsufficientStock, change_stock

from . import codes
from .models import Order, OrderLine, OrderNumberSequence, format_order_number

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
