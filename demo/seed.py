"""Demo data for the localhost demo: accounts, products and product photos.

DEVELOPMENT-ONLY CREDENTIALS. The passwords below are public (they are in the
repository and printed by ``seed_demo``). They exist only so the class demo
can log straight in, and the command refuses to run unless the settings set
``ALLOW_DEMO_SEED = True`` (only ``config/settings/dev.py`` does).

Safe to run repeatedly. What a second run does:

* **Superuser:** created if missing. An existing account with that email is
  never changed, so its password is never overwritten.
* **Staff and customer demo accounts:** created if missing. If they exist,
  their names, role and password are reset to the values below, so the printed
  logins always work. A demo email that now belongs to a superuser is skipped.
* **Products:** created if missing (matched by title). An existing product is
  left as it is: its stock is never overwritten and an inactive product is
  never reactivated. The one exception is the photo below.
* **Stock history:** a product created by this run starts at 0 and reaches its
  demo stock through recorded stock changes (deliveries, plus a few
  adjustments), made by the demo staff account through the stock helper.
  Products that already existed get no new history, so a rerun never
  duplicates history or changes stock.
* **Product photos:** a demo product with no image (or whose image file has
  gone missing from ``media/``) gets its placeholder photo from
  ``demo/images/``, with alt text describing it. An image that is already
  there, such as one staff uploaded, is never replaced. The photos are
  openly licensed; see ``demo/images/CREDITS.md``.
* **Alex's cart:** filled only when Alex's cart has no lines at all, so a rerun
  never undoes changes made during a demo. Active items go in through
  ``Cart.add()`` (capped at stock; out-of-stock items are skipped). One line
  holds the discontinued hoodie, which the cart page hides, to show that
  inactive products are dropped. The cart never changes stock.
* **Demo orders:** eleven orders for Alex, Sam and Jordan, made through the real
  checkout (``place_order()``), so they deduct stock with checkout history
  and get real order numbers and pickup codes. Some then move on through the
  real ``change_status()`` (each move writes its status history): the demo
  staff account moves orders to Preparing and Ready for Pick Up, undoes a
  step on two of them, and cancels one with a reason, and Jordan cancels one
  as the customer. Every cancel puts its stock back. Every move into Ready
  sends the customer's Ready email once the seed is saved (in development it
  prints to the console, above the seed's own output). A customer gets their
  demo orders only if they have no orders at all and an empty cart (so a
  rerun adds none, and nothing left in a cart during a demo is ordered by
  mistake). An order the stock can no longer fill is skipped, changing
  nothing. Pickup codes are never printed.
* **Dates (for the analytics periods):** the orders are placed oldest first,
  at three times worked out from the day the seed runs (``PlacedWhen``,
  ``demo_order_time()``): about six weeks ago (All time only), a time inside
  exactly one of This week and This month, and now. So the three periods
  show different figures on any day (except a month starting on a Monday,
  when This week and This month are the same period). A backdated order's
  checkout, status moves and any cancel are recorded at its own past times,
  through the real services (``demo_clock()`` sets the clock they read;
  history is append-only, so nothing is edited afterwards), and order
  numbers follow the dates. To keep everything in time order, demo accounts
  created by a run joined 90 days before it and a new product's stock
  history starts 60 days before it; if the database already holds later
  order history, or later stock history for an order's products, that order
  is placed at the real time instead. A rerun changes no dates.
* **Superuser override:** one more order for Alex is collected at the
  counter, then the demo superuser overrides it from Picked Up to Cancelled
  through the real ``change_status(actor=Actor.OVERRIDE)``: returned unopened
  the same day. Its stock comes back, its history shows the override with
  the owner's staff-only reason, and Alex sees only the message written for
  customers. If the superuser email doesn't belong to an active superuser,
  this order is skipped, changing nothing.
* **Pickup demo:** four orders are handed over at the counter through the
  real pickup verification (``confirm_handover()``), so they end Picked Up.
  Sam's Ready order gets the fixed demo pickup code (``K7F-29Q``, documented in
  docs/workflow.md) instead of a random one, but only when ``demo_pickup_code()``
  allows it: ``ALLOW_DEMO_SEED`` and ``DEBUG`` are both True and the settings
  define ``DEMO_PICKUP_CODE`` (only ``config/settings/dev.py`` does), so no one
  misconfigured flag can bring a known code into production. It is applied
  only when that order is created, and never if another order already has it.
* **Account status:** Riley (``DISABLED_DEMO_EMAIL``) is a disabled customer.
  The demo staff account disables Riley through the real
  ``disable_customer()``, which writes the account history row. Every run
  puts each demo customer back to their demo status through the real
  ``disable_customer()`` / ``enable_customer()``, by the demo staff account
  with a reason saying so, so the account history never misses a change: a
  customer disabled during a demo is enabled again, and Riley is disabled
  again if enabled. A customer already in their demo status is left alone,
  so a plain rerun writes no history. Orders are never cancelled by it.
* **Login lockouts:** every demo account's login lockout (django-axes failed
  attempts) is cleared, so the lockout demo can be run again straight away.
  Jordan (``LOCKOUT_DEMO_EMAIL``) is the customer for the lockout and
  password-reset demos; a rerun also puts Jordan's demo password back.
* **Alert pop-up:** every run clears the demo staff account's dismissal and
  snooze of the dashboard alert pop-up (its ``AlertState`` row), so the pop-up
  ("2 new orders · N low stock") shows straight away and its demo can be run
  again. Nobody else's alert state is touched.
* Nothing else in the database is touched.
"""

import uuid
from collections import Counter
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime, time, timedelta
from decimal import Decimal
from enum import StrEnum
from pathlib import Path
from unittest import mock

from django.conf import settings
from django.contrib.auth.hashers import check_password
from django.core.files import File
from django.db import transaction
from django.db.models import Max
from django.utils import timezone

from accounts.lockout import clear_lockout
from accounts.models import User
from accounts.services import disable_customer, enable_customer
from cart.models import Cart, CartLine
from catalog.models import Category, Product
from dashboard.alerts import shop_timezone
from dashboard.analytics import Period, period_range
from dashboard.models import AlertState
from orders.codes import is_valid_pickup_code
from orders.models import Order, OrderStatus, OrderStatusChange
from orders.services import (
    CheckoutRefused,
    EmptyCart,
    HandoverRefused,
    TransitionRefused,
    change_status,
    confirm_handover,
    place_order,
)
from orders.transitions import Actor
from stock.models import MovementKind, StockMovement
from stock.services import change_stock


@dataclass(frozen=True)
class DemoAccount:
    email: str
    password: str
    first_name: str
    last_name: str
    role: str  # "superuser", "staff" or "customer"
    # Customers only: the account is disabled by the demo staff account.
    disabled: bool = False


DEMO_ACCOUNTS: list[DemoAccount] = [
    DemoAccount("owner@buffshop.test", "Owner-Demo-Pass-26", "Shop", "Owner", "superuser"),
    DemoAccount("staff@buffshop.test", "Staff-Demo-Pass-26", "Casey", "Morgan", "staff"),
    DemoAccount("alex@buffshop.test", "Customer-Demo-Pass-26", "Alex", "Rivera", "customer"),
    DemoAccount("sam@buffshop.test", "Customer-Demo-Pass-26", "Sam", "Chen", "customer"),
    DemoAccount("jordan@buffshop.test", "Customer-Demo-Pass-26", "Jordan", "Lee", "customer"),
    DemoAccount(
        "riley@buffshop.test",
        "Customer-Demo-Pass-26",
        "Riley",
        "Park",
        "customer",
        disabled=True,
    ),
]


@dataclass(frozen=True)
class DemoStockChange:
    """One recorded stock change in a demo product's history, oldest first."""

    kind: MovementKind  # RECEIVE or ADJUST
    change: int
    reason: str = ""


def received(amount: int, note: str = "") -> DemoStockChange:
    return DemoStockChange(MovementKind.RECEIVE, amount, note)


def adjusted(change: int, reason: str) -> DemoStockChange:
    return DemoStockChange(MovementKind.ADJUST, change, reason)


@dataclass(frozen=True)
class DemoProduct:
    title: str
    category: str
    price: str
    stock: int
    description: str
    threshold: int = 5
    is_active: bool = True
    # How the stock got there, oldest first. It must add up to ``stock``.
    # Left empty, a product with stock gets one delivery of that amount.
    history: tuple[DemoStockChange, ...] = ()
    # Required for every demo product (keyword-only): a file in demo/images/
    # credited in CREDITS.md, and alt text describing that photo.
    image: str = field(kw_only=True)
    alt_text: str = field(kw_only=True)


# The account that records the demo stock history.
STAFF_EMAIL = next(a.email for a in DEMO_ACCOUNTS if a.role == "staff")
OWNER_EMAIL = next(a.email for a in DEMO_ACCOUNTS if a.role == "superuser")
# The customer to lock out, and to reset the password of, in the demo. Not
# Alex (the filled cart) or Sam (the Ready order for the pickup demo).
LOCKOUT_DEMO_EMAIL = "jordan@buffshop.test"
# The disabled customer, with no orders: logging in shows the generic error.
DISABLED_DEMO_EMAIL = next(a.email for a in DEMO_ACCOUNTS if a.disabled)
DISABLED_DEMO_REASON = "Placed several orders and never collected them. Call the shop to discuss."
REENABLED_DEMO_REASON = "Enabled again by seed_demo, so the demo logins work."

# Openly licensed placeholder photos, 800 x 600 JPEGs. Credits: images/CREDITS.md.
DEMO_IMAGE_DIR = Path(__file__).resolve().parent / "images"
HOODIE_PHOTO = {"image": "hoodie.jpg", "alt_text": "A person seen from behind in a red hoodie"}


# 15 active products (some low, some out of stock) and 1 inactive one.
DEMO_PRODUCTS: list[DemoProduct] = [
    # Textbooks
    DemoProduct(
        "Intro to Business Analytics (3rd ed.)",
        "Textbook",
        "89.99",
        12,
        "Required text for CIDM 3330. Covers spreadsheets, data cleaning and dashboards.",
        image="business-analytics.jpg",
        alt_text="A laptop showing bar and pie charts",
    ),
    DemoProduct(
        "Database Systems: Design and Use",
        "Textbook",
        "112.50",
        4,
        "Relational design, SQL and normalisation, with worked examples.",
        history=(
            received(6, "Fall semester order"),
            adjusted(-2, "2 copies water-damaged in storage"),
        ),
        image="database-systems.jpg",
        alt_text="Rows of server racks in a data centre",
    ),
    DemoProduct(
        "Principles of Microeconomics",
        "Textbook",
        "74.00",
        0,
        "Supply, demand and market structures for ECON 2302.",
        history=(
            received(10, "Publisher delivery"),
            adjusted(-10, "Wrong edition delivered, returned to the publisher"),
        ),
        image="microeconomics.jpg",
        alt_text="Three stacks of coins, each taller than the last",
    ),
    DemoProduct(
        "Technical Writing Handbook",
        "Textbook",
        "38.25",
        25,
        "A practical guide to reports, proposals and documentation.",
        image="technical-writing.jpg",
        alt_text="A silver pen resting on a blank writing pad",
    ),
    DemoProduct(
        "Calculus: Early Transcendentals",
        "Textbook",
        "129.99",
        6,
        "Limits, derivatives and integrals. Warns early: threshold 8.",
        threshold=8,
        image="calculus.jpg",
        alt_text="An open maths textbook and a pen on graph paper",
    ),
    # Merchandise (sizes are separate products)
    DemoProduct(
        "Buff Hoodie – Small",
        "Merchandise",
        "44.99",
        18,
        "Maroon fleece hoodie with the Buffs wordmark.",
        **HOODIE_PHOTO,
    ),
    DemoProduct(
        "Buff Hoodie – Medium",
        "Merchandise",
        "44.99",
        3,
        "Maroon fleece hoodie with the Buffs wordmark.",
        history=(received(4), adjusted(-1, "Display sample, taken off sale")),
        **HOODIE_PHOTO,
    ),
    DemoProduct(
        "Buff Hoodie – Large",
        "Merchandise",
        "44.99",
        0,
        "Maroon fleece hoodie with the Buffs wordmark.",
        **HOODIE_PHOTO,
    ),
    DemoProduct(
        "Buffs Logo T-Shirt – Medium",
        "Merchandise",
        "19.99",
        40,
        "Soft cotton tee in heather grey.",
        image="t-shirt.jpg",
        alt_text="Folded t-shirts in grey, navy, red, green and white",
    ),
    DemoProduct(
        "Maroon Water Bottle",
        "Merchandise",
        "14.50",
        22,
        "Insulated 20 oz stainless steel bottle.",
        image="water-bottle.jpg",
        alt_text="Four reusable water bottles in steel and blue",
    ),
    DemoProduct(
        "Buffs Lanyard",
        "Merchandise",
        "5.99",
        2,
        "Maroon lanyard with a safety breakaway. Slow seller: threshold 1.",
        history=(received(1), adjusted(+1, "Recount: found 1 in the back room")),
        threshold=1,
        image="lanyard.jpg",
        alt_text="A teal fabric lanyard laid out flat",
    ),
    # Lab kits
    DemoProduct(
        "Chemistry Lab Kit",
        "Lab Kit",
        "65.00",
        9,
        "Glassware, pipettes and safety gloves for CHEM 1411.",
        image="chemistry-kit.jpg",
        alt_text="Glass beakers and a conical flask holding clear liquid",
    ),
    DemoProduct(
        "Biology Dissection Kit",
        "Lab Kit",
        "72.00",
        5,
        "Stainless steel tools in a zip case for BIOL 1406.",
        image="dissection-kit.jpg",
        alt_text="Stainless steel forceps and scissors laid on a cloth",
    ),
    DemoProduct(
        "Physics Circuits Kit",
        "Lab Kit",
        "58.75",
        0,
        "Breadboard, resistors, LEDs and a multimeter for PHYS 2426.",
        image="circuits-kit.jpg",
        alt_text="A breadboard with chips, LEDs and jumper wires",
    ),
    DemoProduct(
        "Lab Safety Goggles",
        "Lab Kit",
        "12.99",
        30,
        "Anti-fog splash goggles that fit over glasses.",
        history=(
            received(24, "Opening delivery"),
            received(8, "Top-up order"),
            adjusted(-2, "2 pairs cracked in storage"),
        ),
        image="safety-goggles.jpg",
        alt_text="Clear safety glasses with blue arms",
    ),
    # Discontinued: never shown to customers.
    DemoProduct(
        "Buff Hoodie – XS (discontinued)",
        "Merchandise",
        "39.99",
        7,
        "No longer sold.",
        is_active=False,
        **HOODIE_PHOTO,
    ),
]


CART_EMAIL = "alex@buffshop.test"

# Alex's demo cart: (product title, quantity). Active items total 5 units, so
# the header shows "Cart (5)". The discontinued hoodie is stored but hidden.
DEMO_CART: list[tuple[str, int]] = [
    ("Buff Hoodie – Medium", 2),
    ("Chemistry Lab Kit", 1),
    ("Lab Safety Goggles", 2),
    ("Buff Hoodie – XS (discontinued)", 1),
]


@dataclass(frozen=True)
class DemoMove:
    """One status change made to a demo order after checkout, through ``change_status()``."""

    status: OrderStatus
    # Actor.CUSTOMER (the order's customer), Actor.STAFF (the demo staff account),
    # Actor.PICKUP (the demo staff account hands it over with its pickup code), or
    # Actor.OVERRIDE (the demo superuser).
    by: Actor
    reason: str = ""
    # An override into Cancelled only: what the customer sees.
    customer_message: str = ""


def by_staff(status: OrderStatus, reason: str = "") -> DemoMove:
    return DemoMove(status, Actor.STAFF, reason)


CUSTOMER_CANCEL = DemoMove(OrderStatus.CANCELLED, Actor.CUSTOMER)
HANDED_OVER = DemoMove(OrderStatus.PICKED_UP, Actor.PICKUP)


class PlacedWhen(StrEnum):
    """When a demo order is placed, relative to the seed run (see ``demo_order_time()``)."""

    WEEKS_AGO = "weeks_ago"  # about six weeks ago: in All time only
    ONE_PERIOD = "one_period"  # in exactly one of This week and This month
    NOW = "now"  # when the seed runs: in every period


@dataclass(frozen=True)
class DemoOrder:
    """A demo order, placed through the real checkout. ``DEMO_ORDERS`` is oldest first."""

    email: str
    items: tuple[tuple[str, int], ...]  # (product title, quantity)
    placed: PlacedWhen = PlacedWhen.NOW
    # Status changes made straight after it is placed, in order. None: it stays Placed.
    # It ends in the status of the last move.
    moves: tuple[DemoMove, ...] = ()
    # Give it the fixed demo pickup code, if demo_pickup_code() allows it.
    known_code: bool = False

    @property
    def status(self) -> OrderStatus:
        """Where the order ends up."""
        return self.moves[-1].status if self.moves else OrderStatus.PLACED

    @property
    def cancelled(self) -> bool:
        """Whether it ends Cancelled (and so gave its stock back)."""
        return self.status == OrderStatus.CANCELLED


STORE_CANCEL_REASON = "The bottles in stock were dented in delivery. Sorry! Please order again."
# The superuser override demo: the reason is for staff; the customer sees the message.
OVERRIDE_REASON = "Returned unopened within the hour. Refund approved by the owner (till note 17)."
OVERRIDE_CUSTOMER_MESSAGE = "You returned this order, so it was refunded."
OVERRIDE_CANCEL = DemoMove(
    OrderStatus.CANCELLED, Actor.OVERRIDE, OVERRIDE_REASON, OVERRIDE_CUSTOMER_MESSAGE
)

# Only well-stocked products, so every demo stock status stays as listed above.
# Oldest first, the order they are placed in, so order numbers follow the dates.
# Spread over three times (PlacedWhen) so the analytics periods all differ.
# Between them: 2 Placed, 1 Preparing, 1 Ready for Pick Up (with the known demo
# pickup code), 4 Picked Up, 1 cancelled by the customer, 1 cancelled by the
# store, and 1 collected and then cancelled by a superuser override. Several
# have realistic multi-step histories, including staff undoing a step. Every
# move into Ready emails the customer (printed to the console in development),
# as it would for real.
COLLECTED = (by_staff(OrderStatus.PREPARING), by_staff(OrderStatus.READY), HANDED_OVER)

DEMO_ORDERS: list[DemoOrder] = [
    # About six weeks ago: All time only.
    DemoOrder(
        "alex@buffshop.test",
        (("Technical Writing Handbook", 2), ("Intro to Business Analytics (3rd ed.)", 1)),
        moves=COLLECTED,
        placed=PlacedWhen.WEEKS_AGO,
    ),
    DemoOrder(
        "sam@buffshop.test",
        (("Buffs Logo T-Shirt – Medium", 3), ("Buff Hoodie – Small", 1)),
        moves=COLLECTED,
        placed=PlacedWhen.WEEKS_AGO,
    ),
    DemoOrder(
        "jordan@buffshop.test",
        (("Buffs Logo T-Shirt – Medium", 1),),
        moves=(CUSTOMER_CANCEL,),
        placed=PlacedWhen.WEEKS_AGO,
    ),
    # In this week or this month, not both (whichever started first).
    DemoOrder(
        "jordan@buffshop.test",
        (("Technical Writing Handbook", 1), ("Buffs Logo T-Shirt – Medium", 1)),
        # Collected at the counter: handed over through pickup verification.
        moves=COLLECTED,
        placed=PlacedWhen.ONE_PERIOD,
    ),
    DemoOrder(
        "alex@buffshop.test",
        (("Buffs Logo T-Shirt – Medium", 2), ("Buff Hoodie – Small", 1)),
        moves=COLLECTED,
        placed=PlacedWhen.ONE_PERIOD,
    ),
    # When the seed runs: every period.
    DemoOrder(
        "sam@buffshop.test",
        (("Technical Writing Handbook", 1), ("Buffs Logo T-Shirt – Medium", 2)),
    ),
    DemoOrder(
        "sam@buffshop.test",
        (("Maroon Water Bottle", 1),),
        # Marked ready too soon, then undone: Sam gets a Ready email, then it's back
        # to Preparing (the email is simply sent again when it's really ready).
        moves=(
            by_staff(OrderStatus.PREPARING),
            by_staff(OrderStatus.READY),
            by_staff(OrderStatus.PREPARING),
        ),
    ),
    DemoOrder(
        "sam@buffshop.test",
        (("Intro to Business Analytics (3rd ed.)", 1), ("Buff Hoodie – Small", 1)),
        moves=(by_staff(OrderStatus.PREPARING), by_staff(OrderStatus.READY)),
        known_code=True,  # the one to hand over in the demo: K7F-29Q
    ),
    DemoOrder(
        "jordan@buffshop.test",
        (("Intro to Business Analytics (3rd ed.)", 1), ("Buff Hoodie – Small", 1)),
        # Started by mistake, then undone: back in Placed, so it counts in "Orders (N)".
        moves=(by_staff(OrderStatus.PREPARING), by_staff(OrderStatus.PLACED)),
    ),
    DemoOrder(
        "jordan@buffshop.test",
        (("Maroon Water Bottle", 2),),
        moves=(
            by_staff(OrderStatus.PREPARING),
            by_staff(OrderStatus.CANCELLED, STORE_CANCEL_REASON),
        ),
    ),
    DemoOrder(
        "alex@buffshop.test",
        (("Technical Writing Handbook", 1),),
        # Collected, then brought back unopened: the superuser override is the
        # only way out of Picked Up, and it puts the stock back.
        moves=(*COLLECTED, OVERRIDE_CANCEL),
    ),
]

# Demo accounts created by a run joined this long before it.
ACCOUNTS_JOINED_BEFORE = timedelta(days=90)
# A demo product created by a run got its deliveries this long before it, one
# STOCK_STEP apart: before every demo order, so stock history adds up in time order.
STOCK_HISTORY_BEFORE = timedelta(days=60)
STOCK_STEP = timedelta(hours=1)
# How long before the run the WEEKS_AGO orders were placed (always before this
# month and this week), and at what time of day (shop time).
WEEKS_AGO = timedelta(days=42)
WEEKS_AGO_AT = time(10, 0)
# A backdated order's status moves are MOVE_GAP apart, and the orders placed at
# the same PlacedWhen are ORDER_GAP apart, so each finishes before the next
# starts. A ONE_PERIOD slot has 12 hours of room (see demo_order_time()), and
# a test checks DEMO_ORDERS fits in it.
MOVE_GAP = timedelta(hours=1)
ORDER_GAP = timedelta(hours=4)
SLOT_ROOM = timedelta(hours=12)


def demo_order_time(when: PlacedWhen, now: datetime, index: int = 0) -> datetime | None:
    """When the ``index``-th demo order placed ``when`` is placed, for a seed run at ``now``.

    None means the real time. Orders in one slot are ``ORDER_GAP`` apart.
    ``ONE_PERIOD`` starts halfway between the start of this week and the start
    of this month, so it falls in whichever of the two started first and not
    the other; when both start at the same moment (a month beginning on a
    Monday) the periods are the same anyway, so it starts 12 hours before both.
    Either way it starts at least ``SLOT_ROOM`` (12 hours) before the later
    start, leaving room for its orders and their moves.
    """
    if when == PlacedWhen.NOW:
        return None
    if when == PlacedWhen.WEEKS_AGO:
        day = timezone.localtime(now, shop_timezone()).date() - WEEKS_AGO
        start = datetime.combine(day, WEEKS_AGO_AT, tzinfo=shop_timezone())
    else:
        week = period_range(Period.WEEK, now).start
        month = period_range(Period.MONTH, now).start
        if week == month:
            start = week - SLOT_ROOM
        else:
            # In UTC: subtracting two times in one zone ignores a clock change between them.
            early, late = sorted(moment.astimezone(UTC) for moment in (week, month))
            start = early + (late - early) / 2
    return start + index * ORDER_GAP


@contextmanager
def demo_clock(moment: datetime | None) -> Iterator[None]:
    """Make everything inside happen at ``moment`` (None: leave the clock alone).

    DEVELOPMENT ONLY, for seed_demo. The services stamp their records with
    ``timezone.now()`` when they write them (an order's ``placed_at``, status
    history, stock history), and history is append-only, so the seed sets the
    clock instead of editing dates afterwards: everything a past demo order
    did is recorded at the same past time, through the real services.
    """
    if moment is None:
        yield
        return
    with mock.patch.object(timezone, "now", return_value=moment):
        yield


def _latest_history(products: list[Product]) -> datetime | None:
    """The latest moment already recorded for orders, or for ``products``' stock."""
    moments = [
        Order.objects.aggregate(latest=Max("placed_at"))["latest"],
        OrderStatusChange.objects.aggregate(latest=Max("changed_at"))["latest"],
        StockMovement.objects.filter(product__in=products).aggregate(latest=Max("created_at"))[
            "latest"
        ],
    ]
    return max((moment for moment in moments if moment is not None), default=None)


def demo_order_units() -> Counter:
    """Units of each product the demo orders keep, by title (cancelled orders gave theirs back)."""
    units: Counter = Counter()
    for order in DEMO_ORDERS:
        if not order.cancelled:
            for title, quantity in order.items:
                units[title] += quantity
    return units


@dataclass
class SeedReport:
    """What a seed run did, for the command to print."""

    # (account, what happened, whether the documented password works for it)
    accounts: list[tuple[DemoAccount, str, bool]] = field(default_factory=list)
    products_created: int = 0
    products_existing: int = 0
    images_attached: int = 0
    stock_changes_recorded: int = 0
    # Lines put in Alex's cart by this run (0 if the cart already had lines).
    cart_lines_added: int = 0
    # The demo orders placed by this run: (order number, where it ended up in words).
    orders_placed: list[tuple[str, str]] = field(default_factory=list)
    # The order given the fixed demo pickup code by this run, if any (never the code).
    known_code_order: str = ""
    # Demo accounts whose login lockout this run cleared.
    lockouts_cleared: list[str] = field(default_factory=list)
    # Demo customers disabled or enabled by this run, in words.
    account_status_changes: list[str] = field(default_factory=list)
    # Whether this run cleared the demo staff account's alert dismissal or snooze.
    alert_reset: bool = False


def _still_has_demo_password(user: User, account: DemoAccount) -> bool:
    """Whether ``user``'s stored password is still the documented one. Read-only."""
    return check_password(account.password, user.password)


def _seed_account(account: DemoAccount, joined: datetime) -> tuple[str, bool]:
    """Create or refresh one demo account. A new account joined at ``joined``.

    Returns what happened, in words, and whether the documented password
    works for the account (so the command knows whether to print it).
    """
    user = User.objects.filter(email=account.email).first()

    if account.role == "superuser":
        if user is None:
            User.objects.create_superuser(
                account.email,
                account.password,
                first_name=account.first_name,
                last_name=account.last_name,
                date_joined=joined,
            )
            return "created", True
        # Never overwrite an existing superuser (or any account using this email).
        if _still_has_demo_password(user, account):
            return "already there, unchanged", True
        return "already there, unchanged (password was changed, not shown)", False

    if user is not None and user.is_superuser:
        return "belongs to a superuser, skipped (password not shown)", False

    status = "reset" if user is not None else "created"
    if user is None:
        user = User(email=account.email, date_joined=joined)
    user.first_name = account.first_name
    user.last_name = account.last_name
    user.is_staff = account.role == "staff"
    if account.role == "staff":
        user.is_active = True
    # A customer's status changes only through _seed_account_status(), which
    # records it in the account history.
    user.set_password(account.password)
    user.save()
    return status, True


def _seed_account_status(account: DemoAccount, staff: User) -> str:
    """Put a demo customer back to their demo status through the real services.

    Returns what changed in words, or "" if nothing did. Each change writes an
    account history row by the demo staff account.
    """
    if account.role != "customer":
        return ""
    user = User.objects.customers().filter(email=account.email).first()
    if user is None or user.is_active != account.disabled:
        return ""
    if account.disabled:
        disable_customer(user, by=staff, reason=DISABLED_DEMO_REASON)
        return f"{account.email} disabled"
    enable_customer(user, by=staff, reason=REENABLED_DEMO_REASON)
    return f"{account.email} enabled again"


def _attach_demo_photo(product: Product, item: DemoProduct) -> bool:
    """Give ``product`` its demo photo if it has none, or its file has gone missing.

    An image that is already stored, such as one uploaded by staff, is never
    replaced. Returns whether a photo was attached. The stored copy gets a
    random name, like every product image.
    """
    if product.image and product.image.storage.exists(product.image.name):
        return False
    with open(DEMO_IMAGE_DIR / item.image, "rb") as photo:
        product.image = File(photo, name=item.image)
        product.alt_text = item.alt_text
        product.save(update_fields=["image", "alt_text"])
    return True


def stock_history_for(item: DemoProduct) -> tuple[DemoStockChange, ...]:
    """The stock changes that bring ``item`` from 0 to its demo stock, oldest first."""
    if item.history:
        return item.history
    if item.stock:
        return (received(item.stock, "Opening delivery"),)
    return ()


def _record_stock_history(product: Product, item: DemoProduct, staff: User, start) -> int:
    """Bring a newly created ``product`` to its demo stock through the stock helper.

    The changes are recorded from ``start``, one ``STOCK_STEP`` apart.
    Returns how many stock changes were recorded.
    """
    history = stock_history_for(item)
    for index, step in enumerate(history):
        with demo_clock(start + index * STOCK_STEP):
            change_stock(product, step.change, kind=step.kind, user=staff, reason=step.reason)
    return len(history)


def _fill_demo_cart() -> int:
    """Fill Alex's cart if it has no lines. Returns how many lines were added."""
    user = User.objects.filter(email=CART_EMAIL, is_superuser=False).first()
    if user is None:
        return 0
    cart = Cart.objects.for_user(user)
    if cart.lines.exists():
        return 0
    added = 0
    for title, quantity in DEMO_CART:
        product = Product.objects.filter(title=title).first()
        if product is None:
            continue
        if product.is_active:
            added += not cart.add(product, quantity).removed
        else:
            # Cart.add() refuses inactive products; this line exists to be hidden.
            CartLine.objects.create(cart=cart, product=product, quantity=quantity)
            added += 1
    return added


def demo_pickup_code() -> str | None:
    """The fixed demo pickup code, or None unless every safeguard allows it.

    All three must hold, so no single misconfigured setting can enable it:
    ``ALLOW_DEMO_SEED`` is True, ``DEBUG`` is True, and ``DEMO_PICKUP_CODE``
    is set to a valid code (only ``config/settings/dev.py`` sets it).
    """
    code = getattr(settings, "DEMO_PICKUP_CODE", None)
    if getattr(settings, "ALLOW_DEMO_SEED", False) is not True or settings.DEBUG is not True:
        return None
    if not isinstance(code, str) or not is_valid_pickup_code(code):
        return None
    return code


def _apply_demo_pickup_code(order: Order) -> bool:
    """Give a just-placed demo ``order`` the fixed demo code, if allowed and unused.

    Returns whether it was applied. Never prints or logs the code.
    """
    code = demo_pickup_code()
    if code is None or Order.objects.filter(pickup_code=code).exists():
        return False
    Order.objects.filter(pk=order.pk).update(pickup_code=code)
    order.pickup_code = code
    return True


def _eligible_customers() -> set[str]:
    """Emails of the demo customers who get their demo orders: no orders, empty cart."""
    eligible = set()
    for email in dict.fromkeys(order.email for order in DEMO_ORDERS):
        user = User.objects.filter(email=email, is_staff=False, is_superuser=False).first()
        if user is None or user.orders.exists():
            continue
        if Cart.objects.for_user(user).lines.exists():  # never order what was left in a cart
            continue
        eligible.add(email)
    return eligible


def _place_demo_orders(staff: User, report: SeedReport, now: datetime) -> list[tuple[str, str]]:
    """Place the demo orders for customers who have none, oldest first, then make their moves.

    A backdated order (``demo_order_time()``) and its moves happen at their
    past times, ``MOVE_GAP`` apart; if the database already has later order
    history, or later stock history for its products, it is placed at the real
    time instead, so nothing is ever dated before what it follows.
    Returns each new order's number and final status in words.
    """
    placed: list[tuple[str, str]] = []
    eligible = _eligible_customers()
    owner = User.objects.filter(email=OWNER_EMAIL, is_superuser=True, is_active=True).first()
    in_slot: Counter = Counter()  # orders placed so far at each PlacedWhen
    for demo in DEMO_ORDERS:
        if demo.email not in eligible:
            continue
        when = demo_order_time(demo.placed, now, in_slot[demo.placed])
        in_slot[demo.placed] += 1
        user = User.objects.get(email=demo.email)
        cart = Cart.objects.for_user(user)
        # (product, quantity) for the items still sold; a missing one is left out.
        items = [
            (product, quantity)
            for title, quantity in demo.items
            if (product := Product.objects.active().filter(title=title).first()) is not None
        ]
        products = [product for product, _ in items]
        latest = _latest_history(products)
        if when is not None and latest is not None and when <= latest:
            when = None
        try:
            # Its own savepoint: a refused order also takes back its cart lines.
            with transaction.atomic():
                for product, quantity in items:
                    cart.add(product, quantity)
                with demo_clock(when):
                    order = place_order(user, submission_token=uuid.uuid4()).order
                if demo.known_code and _apply_demo_pickup_code(order):
                    report.known_code_order = order.order_number
                for step, move in enumerate(demo.moves, start=1):
                    with demo_clock(when and when + step * MOVE_GAP):
                        _make_demo_move(order, move, user, staff, owner)
        except (CheckoutRefused, EmptyCart, HandoverRefused, TransitionRefused):
            # Stock changed during a demo, the demo staff account's pickup
            # checks are paused, or there is no demo superuser to override:
            # skip it, nothing changed.
            continue
        shown = order.cancellation_display or order.get_status_display()
        placed.append((order.order_number, shown))
    return placed


def _make_demo_move(
    order: Order, move: DemoMove, customer: User, staff: User, owner: User | None
) -> None:
    """One demo status move, through the real services."""
    if move.by == Actor.OVERRIDE:
        if owner is None:
            raise TransitionRefused("No active demo superuser to make the override.")
        change_status(
            order,
            move.status,
            actor=Actor.OVERRIDE,
            user=owner,
            reason=move.reason,
            customer_message=move.customer_message,
        )
        return
    if move.by == Actor.PICKUP:
        # The real handover: the code is checked, as at the counter.
        confirm_handover(order.pickup_code, user=staff)
        order.refresh_from_db()
        return
    # The real status change: a history row each, and a cancel puts the stock back.
    change_status(
        order,
        move.status,
        actor=move.by,
        user=customer if move.by == Actor.CUSTOMER else staff,
        reason=move.reason,
    )


def seed_demo() -> SeedReport:
    """Create the demo accounts and products, following the rules in this module's docstring.

    Idempotent: a second run creates nothing new. Callers must check
    ``settings.ALLOW_DEMO_SEED`` first (the ``seed_demo`` command does).
    """
    report = SeedReport()
    now = timezone.now()
    with transaction.atomic():
        for account in DEMO_ACCOUNTS:
            status, password_works = _seed_account(account, joined=now - ACCOUNTS_JOINED_BEFORE)
            report.accounts.append((account, status, password_works))
            if clear_lockout(account.email):
                report.lockouts_cleared.append(account.email)
        staff = User.objects.get(email=STAFF_EMAIL)
        report.alert_reset = AlertState.objects.filter(user=staff).delete()[0] > 0
        for account in DEMO_ACCOUNTS:
            if changed := _seed_account_status(account, staff):
                report.account_status_changes.append(changed)

        for item in DEMO_PRODUCTS:
            category, _ = Category.objects.get_or_create(name=item.category)
            product, created = Product.objects.get_or_create(
                title=item.title,
                defaults={
                    "category": category,
                    "description": item.description,
                    "price": Decimal(item.price),
                    # Starts at 0; the stock history below brings it to item.stock.
                    "stock": 0,
                    "low_stock_threshold": item.threshold,
                    "is_active": item.is_active,
                },
            )
            if created:
                report.products_created += 1
                report.stock_changes_recorded += _record_stock_history(
                    product, item, staff, start=now - STOCK_HISTORY_BEFORE
                )
            else:
                report.products_existing += 1
            if _attach_demo_photo(product, item):
                report.images_attached += 1

        report.orders_placed = _place_demo_orders(staff, report, now)
        report.cart_lines_added = _fill_demo_cart()
    return report
