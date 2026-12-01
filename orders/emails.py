"""The "Ready for Pick Up" email, sent to the customer when an order enters Ready.

``orders.services.change_status()`` queues it with ``transaction.on_commit()``,
so it goes out only after the status change is saved, and never inside a
transaction (which would hold SQLite's write lock while the mail is sent).

The email has the order number and never the pickup code: anyone who reads it
must not be able to collect the order. The templates are given only the values
listed in ``ready_email()``, never the order itself, so they can't reach the code.
"""

import logging

from django.conf import settings
from django.core.mail import EmailMessage
from django.template.loader import render_to_string
from django.urls import reverse

from .models import Order

logger = logging.getLogger(__name__)


def ready_email(order: Order) -> EmailMessage:
    """The "Ready for Pick Up" email for ``order``, addressed to its customer, not yet sent."""
    lines = list(order.lines.all())
    context = {
        "first_name": order.user.first_name,
        "order_number": order.order_number,
        "lines": [
            {
                "quantity": line.quantity,
                "product_name": line.product_name,
                "line_total": line.line_total,
            }
            for line in lines
        ],
        "total": order.total,
        "order_url": settings.SITE_URL.rstrip("/")
        + reverse("orders:detail", kwargs={"order_number": order.order_number}),
    }
    # One line: a newline in a subject is refused by the mail headers.
    subject = " ".join(render_to_string("orders/emails/ready_subject.txt", context).split())
    body = render_to_string("orders/emails/ready_body.txt", context)
    return EmailMessage(subject, body, to=[order.user.email])


def send_ready_email(order: Order) -> bool:
    """Send ``order``'s "Ready for Pick Up" email to its customer.

    Call it only after the move into Ready is saved (``change_status()`` does,
    through ``transaction.on_commit()``). A failure never reaches the caller and
    never touches the order: it is logged, naming the order number only (never
    the pickup code or the customer's address), and the order stays Ready.

    Returns:
        Whether the email was sent.
    """
    try:
        ready_email(order).send()
    except Exception:
        # Any failure (mail server down, bad address, template error): the
        # status change is already saved, so log it for staff and carry on.
        logger.exception(
            "Couldn't send the Ready for Pick Up email for order %s.", order.order_number
        )
        return False
    return True
