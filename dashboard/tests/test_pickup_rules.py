"""The Phase 10 TDD rules for pickup verification (FR-A2).

1. A typed code is normalised and matches a Ready order.
2. Every other code is rejected with the right message, and nothing changes.
3. Handover can't be confirmed twice: one pickup is recorded, once.
"""

import html as html_module
import re
from decimal import Decimal

import pytest
from django.urls import reverse

from accounts.tests.factories import StaffFactory, UserFactory
from catalog.tests.factories import ProductFactory
from orders.models import OrderStatus, OrderStatusChange
from orders.tests.factories import OrderFactory, OrderLineFactory
from stock.models import StockMovement

pytestmark = pytest.mark.django_db

PICKUP = reverse("dashboard:pickup")
CONFIRM = reverse("dashboard:pickup_confirm")


def result_region(response) -> str:
    """The pickup result: the whole htmx partial, or the #pickup-result part of the page."""
    html = response.content.decode()
    if response.wsgi_request.headers.get("HX-Request") == "true":
        assert "<html" not in html, "htmx should get only the result partial"
        return html
    assert 'id="pickup-result"' in html
    return html.split('id="pickup-result"', 1)[1]


def as_text(html: str) -> str:
    """The words a reader gets: tags removed, entities decoded, whitespace collapsed."""
    return " ".join(html_module.unescape(re.sub(r"<[^>]+>", " ", html)).split())


@pytest.mark.parametrize("htmx", [False, True], ids=["plain-post", "htmx"])
@pytest.mark.parametrize("typed", ["K7F-29Q", "k7f29q", " k7f-29q "])
def test_typed_code_matches_ready_order(client, typed, htmx):
    customer = UserFactory(first_name="Sam", last_name="Chen")
    order = OrderFactory(user=customer, status=OrderStatus.READY, pickup_code="K7F29Q")
    hoodie = ProductFactory(title="Buff Hoodie – Small", price=Decimal("44.99"))
    goggles = ProductFactory(title="Lab Safety Goggles", price=Decimal("12.99"))
    OrderLineFactory(order=order, product=hoodie, quantity=2)
    OrderLineFactory(order=order, product=goggles, quantity=1)
    client.force_login(StaffFactory(is_superuser=False))

    headers = {"HX-Request": "true"} if htmx else {}
    response = client.post(PICKUP, {"code": typed}, headers=headers)

    assert response.status_code == 200
    result = result_region(response)
    # The preview: whose order it is and what's in it, ready to hand over.
    assert order.order_number in result
    assert "Sam Chen" in result
    text = as_text(result)
    # Each item with its quantity, and what the customer pays: 2 × 44.99 + 12.99.
    assert "2 × Buff Hoodie – Small" in text
    assert "1 × Lab Safety Goggles" in text
    assert "Total to collect: $102.97" in text
    assert "Confirm Handover" in result
    # Checking a code changes nothing: only Confirm Handover does.
    order.refresh_from_db()
    assert order.status == OrderStatus.READY
    assert not OrderStatusChange.objects.filter(order=order).exists()


MALFORMED = (
    "Not a valid pickup code. Codes contain 6 characters using permitted letters and "
    "digits 2–9. The letters I and O are not used. Example: ABC-234."
)

REJECTIONS = {
    "unknown": (
        None,
        "ABC-234",
        "Not found. No order has this pickup code. Check it with the customer and try again.",
    ),
    "picked-up": (
        OrderStatus.PICKED_UP,
        "K7F-29Q",
        "Already used. Order {number} has already been picked up, "
        "so this code can't be used again.",
    ),
    "cancelled": (
        OrderStatus.CANCELLED,
        "K7F-29Q",
        "Cancelled. Order {number} was cancelled, so its pickup code no longer works.",
    ),
    "placed": (
        OrderStatus.PLACED,
        "K7F-29Q",
        "Not ready yet. Order {number} is Placed. "
        "It can be handed over once it is Ready for Pick Up.",
    ),
    "preparing": (
        OrderStatus.PREPARING,
        "K7F-29Q",
        "Not ready yet. Order {number} is Preparing. "
        "It can be handed over once it is Ready for Pick Up.",
    ),
    "malformed": (OrderStatus.READY, "K7F-29O", MALFORMED),  # O is never in a code
}


@pytest.mark.parametrize("htmx", [False, True], ids=["plain-post", "htmx"])
@pytest.mark.parametrize("case", REJECTIONS.values(), ids=REJECTIONS.keys())
def test_code_rejection_messages(client, case, htmx):
    status, typed, expected = case
    # An order with code K7F29Q in the given status (or no order at all). Its
    # customer, items and total must never be shown for a rejected code.
    order = None
    if status:
        customer = UserFactory(first_name="Morgan", last_name="Blackwood")
        order = OrderFactory(user=customer, status=status, pickup_code="K7F29Q")
        product = ProductFactory(title="Physics Circuits Kit", price=Decimal("58.75"))
        OrderLineFactory(order=order, product=product, quantity=3)
    client.force_login(StaffFactory(is_superuser=False))

    headers = {"HX-Request": "true"} if htmx else {}
    response = client.post(PICKUP, {"code": typed}, headers=headers)

    assert response.status_code == 200
    result = result_region(response)
    text = as_text(result)
    number = order.order_number if order else ""
    assert expected.format(number=number) in text
    # Nothing about the customer or their order, and nothing to confirm.
    for private in ("Morgan", "Blackwood", "Physics Circuits Kit", "58.75", "176.25"):
        assert private not in text
    assert "Total to collect" not in text
    assert "Confirm Handover" not in result
    # Nothing changed.
    if order:
        order.refresh_from_db()
        assert order.status == status
    assert not OrderStatusChange.objects.exists()


def test_malformed_example_is_a_real_pickup_code():
    """The example in the malformed-code message must itself be a valid code."""
    from orders.codes import PICKUP_CODE_ALPHABET, PICKUP_CODE_LENGTH, normalize_pickup_code

    example = MALFORMED.rsplit("Example: ", 1)[1].rstrip(".")
    code = normalize_pickup_code(example)
    assert len(code) == PICKUP_CODE_LENGTH
    assert set(code) <= set(PICKUP_CODE_ALPHABET)
    assert not set("IO01") & set(PICKUP_CODE_ALPHABET)


def test_confirm_handover_twice_records_one_pickup(client):
    customer = UserFactory(first_name="Sam", last_name="Chen")
    product = ProductFactory(stock=5)
    order = OrderFactory(user=customer, status=OrderStatus.READY, pickup_code="K7F29Q")
    OrderLineFactory(order=order, product=product, quantity=2)
    staff = StaffFactory(is_superuser=False)
    client.force_login(staff)

    # Two clicks on Confirm Handover (no JavaScript: a redirect after success).
    first = client.post(CONFIRM, {"code": "k7f-29q"}, follow=True)
    second = client.post(CONFIRM, {"code": "K7F-29Q"}, follow=True)

    order.refresh_from_db()
    assert order.status == OrderStatus.PICKED_UP
    changes = OrderStatusChange.objects.filter(order=order)
    assert [(c.old_status, c.new_status, c.changed_by, c.reason) for c in changes] == [
        (OrderStatus.READY, OrderStatus.PICKED_UP, staff, "Pickup code checked at handover")
    ]
    assert first.status_code == 200
    assert f"Handed over. Order {order.order_number} for Sam Chen is now Picked Up." in as_text(
        first.content.decode()
    )
    # The second click is told why, on a normal page, not an error page.
    assert second.status_code == 200
    assert (
        f"Already used. Order {order.order_number} has already been picked up, "
        "so this code can't be used again." in as_text(result_region(second))
    )
    # A handover never touches stock.
    product.refresh_from_db()
    assert product.stock == 5
    assert not StockMovement.objects.filter(order=order).exists()
