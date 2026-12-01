"""The two Ready-email rules built test-first (Phase 9 TDD)."""

import logging
from smtplib import SMTPException

import pytest
from django.core.mail.backends.base import BaseEmailBackend

from accounts.tests.factories import StaffFactory
from orders.models import OrderStatus, OrderStatusChange
from orders.services import change_status
from orders.tests.factories import OrderFactory, OrderLineFactory
from orders.transitions import Actor

pytestmark = pytest.mark.django_db

# A known code, so the test can look for it in every form a reader might see.
PICKUP_CODE = "K7F29Q"
EVERY_FORM_OF_THE_CODE = ("K7F29Q", "K7F-29Q", "k7f29q", "k7f-29q")


def test_ready_email_never_contains_pickup_code(mailoutbox, django_capture_on_commit_callbacks):
    """Entering Ready emails the customer once: the order number, never the pickup code."""
    order = OrderFactory(status=OrderStatus.PREPARING, pickup_code=PICKUP_CODE)
    OrderLineFactory(order=order)

    with django_capture_on_commit_callbacks(execute=True):
        change_status(order, OrderStatus.READY, actor=Actor.STAFF, user=StaffFactory())

    assert len(mailoutbox) == 1
    email = mailoutbox[0]
    assert email.to == [order.user.email]
    assert order.order_number in email.subject
    assert order.order_number in email.body
    for form in EVERY_FORM_OF_THE_CODE:
        assert form.lower() not in email.subject.lower()
        assert form.lower() not in email.body.lower()


class FailingMailBackend(BaseEmailBackend):
    """A mail backend whose server is always down."""

    def send_messages(self, email_messages):
        raise SMTPException("Mail server unavailable")


def test_email_failure_does_not_block_ready(settings, caplog, django_capture_on_commit_callbacks):
    """A failed send leaves the order Ready with its history, and is logged without the code."""
    settings.MAILERS = {"default": {"BACKEND": f"{__name__}.FailingMailBackend"}}
    order = OrderFactory(status=OrderStatus.PREPARING, pickup_code=PICKUP_CODE)
    OrderLineFactory(order=order)

    with caplog.at_level(logging.ERROR), django_capture_on_commit_callbacks(execute=True):
        change_status(order, OrderStatus.READY, actor=Actor.STAFF, user=StaffFactory())

    order.refresh_from_db()
    assert order.status == OrderStatus.READY
    history = OrderStatusChange.objects.filter(order=order)
    assert [(c.old_status, c.new_status) for c in history] == [
        (OrderStatus.PREPARING, OrderStatus.READY)
    ]
    # The orders app logs the failure itself, naming the order, so whoever reads
    # the log knows which customer wasn't told.
    app_errors = [
        record
        for record in caplog.records
        if record.name.startswith("orders") and record.levelno >= logging.ERROR
    ]
    assert len(app_errors) == 1
    assert order.order_number in app_errors[0].getMessage()
    for form in EVERY_FORM_OF_THE_CODE:
        assert form.lower() not in caplog.text.lower()  # message and traceback
