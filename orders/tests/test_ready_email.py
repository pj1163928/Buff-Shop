"""The Ready for Pick Up email beyond the two TDD rules: who gets it and when,
what it says, the console in development, and the failure log."""

import logging

import pytest
from django.db import transaction

from accounts.tests.factories import StaffFactory, SuperuserFactory, UserFactory
from orders.emails import ready_email, send_ready_email
from orders.models import Order, OrderStatus
from orders.services import StaleStatus, change_status
from orders.tests.factories import OrderFactory, OrderLineFactory
from orders.transitions import TRANSITIONS, Actor

pytestmark = pytest.mark.django_db

S = OrderStatus


def move(order, new_status, actor=Actor.STAFF, user=None, reason=""):
    """A real status change, with its after-commit callbacks (the email) run."""
    if user is None:
        if actor == Actor.CUSTOMER:
            user = order.user
        else:
            user = SuperuserFactory() if actor == Actor.OVERRIDE else StaffFactory()
    return change_status(order, new_status, actor=actor, user=user, reason=reason)


# --- When it is sent ---------------------------------------------------------------

OTHER_MOVES = [
    (old, new, actor)
    for (old, new), actors in TRANSITIONS.items()
    for actor in actors
    if new != S.READY and actor != Actor.PICKUP  # Picked Up has its own route (Phase 10)
]


@pytest.mark.parametrize(
    ("old", "new", "actor"),
    OTHER_MOVES,
    ids=[f"{old.value}-to-{new.value}-by-{actor}" for old, new, actor in OTHER_MOVES],
)
def test_moves_to_any_other_status_send_no_email(
    old, new, actor, mailoutbox, django_capture_on_commit_callbacks
):
    order = OrderFactory(status=old)
    OrderLineFactory(order=order)
    with django_capture_on_commit_callbacks(execute=True):
        move(order, new, actor, reason="Out of stock")
    assert order.status == new
    assert mailoutbox == []


def test_every_move_into_ready_is_covered():
    """If a new route into Ready is added to the table, these tests must be revisited."""
    into_ready = [
        (old, actor)
        for (old, new), actors in TRANSITIONS.items()
        if new == S.READY
        for actor in actors
    ]
    assert sorted(into_ready) == sorted(
        [
            (S.PREPARING, Actor.STAFF),
            # The superuser override (Phase 17): tested in orders/tests/test_override.py.
            (S.PLACED, Actor.OVERRIDE),
            (S.PREPARING, Actor.OVERRIDE),
            (S.PICKED_UP, Actor.OVERRIDE),
        ]
    )


def test_a_ready_bounce_sends_the_email_again(mailoutbox, django_capture_on_commit_callbacks):
    order = OrderFactory(status=S.PREPARING)
    OrderLineFactory(order=order)
    with django_capture_on_commit_callbacks(execute=True):
        move(order, S.READY)
        move(order, S.PREPARING)
        move(order, S.READY)
    assert len(mailoutbox) == 2
    assert all(order.order_number in email.subject for email in mailoutbox)


def test_no_email_until_the_change_is_saved(mailoutbox, django_capture_on_commit_callbacks):
    order = OrderFactory(status=S.PREPARING)
    OrderLineFactory(order=order)
    with django_capture_on_commit_callbacks(execute=False) as callbacks:
        move(order, S.READY)
        assert mailoutbox == []  # still inside the transaction: nothing sent yet
    assert len(callbacks) == 1


def test_a_rolled_back_change_sends_no_email(mailoutbox, django_capture_on_commit_callbacks):
    order = OrderFactory(status=S.PREPARING)
    OrderLineFactory(order=order)
    with (
        django_capture_on_commit_callbacks(execute=True),
        pytest.raises(RuntimeError),
        transaction.atomic(),
    ):
        move(order, S.READY)
        raise RuntimeError("something later in the same transaction failed")
    order.refresh_from_db()
    assert order.status == S.PREPARING
    assert mailoutbox == []


def test_a_stale_move_into_ready_sends_no_email(mailoutbox, django_capture_on_commit_callbacks):
    order = OrderFactory(status=S.PREPARING)
    OrderLineFactory(order=order)
    with django_capture_on_commit_callbacks(execute=True):
        move(order, S.READY)
        stale_copy = Order.objects.get(pk=order.pk)
        stale_copy.status = S.PREPARING  # a page that still showed Preparing
        with pytest.raises(StaleStatus):
            move(stale_copy, S.READY)
    assert len(mailoutbox) == 1


# --- What it says ------------------------------------------------------------------


def test_ready_email_greets_the_customer_lists_the_items_and_links_the_order(
    settings, mailoutbox, django_capture_on_commit_callbacks
):
    settings.SITE_URL = "https://shop.example.edu/"
    customer = UserFactory(first_name="Sam", email="sam@example.edu")
    order = OrderFactory(user=customer, status=S.PREPARING)
    OrderLineFactory(
        order=order, product_name="Buff Hoodie – Medium", unit_price="44.99", quantity=2
    )
    OrderLineFactory(order=order, product_name="Lab Safety Goggles", unit_price="9.50", quantity=1)

    with django_capture_on_commit_callbacks(execute=True):
        move(order, S.READY)

    email = mailoutbox[0]
    assert email.to == ["sam@example.edu"]
    assert email.from_email == settings.DEFAULT_FROM_EMAIL
    assert email.subject == f"Your Buff Shop order {order.order_number} is ready for pick up"
    assert "Hi Sam," in email.body
    assert "2 × Buff Hoodie – Medium  $89.98" in email.body
    assert "1 × Lab Safety Goggles  $9.50" in email.body
    assert "Total to pay at pickup: $99.48" in email.body
    assert f"https://shop.example.edu/orders/{order.order_number}/" in email.body
    assert "we never send pickup codes by email" in email.body


def test_ready_email_is_plain_text_without_html_escaping():
    customer = UserFactory(first_name="Sinéad O'Brien")
    order = OrderFactory(user=customer, status=S.READY)
    OrderLineFactory(order=order, product_name="Mugs & Cups <set>")
    email = ready_email(order)
    assert "Hi Sinéad O'Brien," in email.body
    assert "Mugs & Cups <set>" in email.body
    assert "&amp;" not in email.body and "&#x27;" not in email.body
    assert email.content_subtype == "plain"


@pytest.mark.parametrize("attempt", range(20))
def test_ready_email_never_contains_any_random_pickup_code(attempt):
    """The TDD rule used a fixed code; this checks many random ones, in every form."""
    order = OrderFactory(status=S.READY)
    OrderLineFactory(order=order)
    email = ready_email(order)
    text = f"{email.subject}\n{email.body}".lower()
    for form in {order.pickup_code, order.pickup_code_display}:
        assert form.lower() not in text


def test_development_prints_the_email_to_the_console(
    settings, capsys, django_capture_on_commit_callbacks
):
    from config.settings import dev

    settings.MAILERS = dev.MAILERS  # the console backend, as in development
    order = OrderFactory(status=S.PREPARING)
    OrderLineFactory(order=order, product_name="Buff Hoodie – Small", quantity=2)
    with django_capture_on_commit_callbacks(execute=True):
        move(order, S.READY)
    printed = capsys.readouterr().out
    assert f"Subject: Your Buff Shop order {order.order_number} is ready for pick up" in printed
    # Readable text, not quoted-printable ("=C3=97" and lines broken with "=").
    assert "2 × Buff Hoodie – Small" in printed
    assert "Content-Transfer-Encoding: 8bit" in printed
    assert order.pickup_code not in printed and order.pickup_code_display not in printed


# --- When it fails -----------------------------------------------------------------


def test_any_failure_is_logged_once_and_returns_false(monkeypatch, caplog):
    """Not only the mail server: a failure building the email is caught too."""
    order = OrderFactory(status=S.READY)

    def broken(*args, **kwargs):
        raise LookupError("template missing")

    monkeypatch.setattr("orders.emails.render_to_string", broken)
    with caplog.at_level(logging.ERROR, logger="orders"):
        assert send_ready_email(order) is False
    [record] = [r for r in caplog.records if r.name == "orders.emails"]
    assert record.getMessage() == (
        f"Couldn't send the Ready for Pick Up email for order {order.order_number}."
    )
    assert record.exc_info is not None  # the traceback is kept for whoever fixes it


def test_a_successful_send_returns_true(mailoutbox):
    order = OrderFactory(status=S.READY)
    assert send_ready_email(order) is True
    assert len(mailoutbox) == 1


def test_the_orders_logger_prints_errors_to_the_console():
    from config.settings import base

    config = base.LOGGING["loggers"]["orders"]
    assert config["handlers"] == ["console"]
    assert logging.getLevelName(config["level"]) <= logging.ERROR
