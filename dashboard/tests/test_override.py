"""The override panel on the staff order page and its POST route (Phase 17).

The three TDD rules are in ``test_override_rules.py``; the service in
``orders/tests/test_override.py``.
"""

import re

import pytest
from django.test import Client
from django.urls import reverse

from accounts.tests.factories import StaffFactory, SuperuserFactory
from catalog.tests.factories import ProductFactory
from orders.models import Order, OrderStatus, OrderStatusChange
from orders.services import change_status
from orders.tests.factories import OrderFactory, OrderLineFactory
from orders.transitions import Actor

pytestmark = pytest.mark.django_db

S = OrderStatus
INTERNAL = "Till miscount, see incident log 42"


@pytest.fixture
def owner():
    return SuperuserFactory()


@pytest.fixture
def owner_client(client, owner):
    client.force_login(owner)
    return client


def detail(order):
    return reverse("dashboard:order_detail", args=[order.order_number])


def override_url(order):
    return reverse("dashboard:order_override", args=[order.order_number])


def page(client, order) -> str:
    return client.get(detail(order)).content.decode()


def options(html: str) -> list[str]:
    start = html.index('name="new_status"')
    end = html.index("</select>", start)
    return [
        chunk.split('"')[0]
        for chunk in html[start:end].split('<option value="')[1:]
        if chunk.split('"')[0]
    ]


# --- The panel -------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("status", "offered"),
    [
        (S.PLACED, ["preparing", "ready", "cancelled"]),
        (S.PREPARING, ["placed", "ready", "cancelled"]),
        (S.READY, ["placed", "preparing", "cancelled"]),
        (S.PICKED_UP, ["placed", "preparing", "ready", "cancelled"]),
    ],
)
def test_the_superuser_is_offered_only_what_the_table_allows(owner_client, status, offered):
    order = OrderFactory(status=status)
    html = page(owner_client, order)
    assert 'id="override-panel"' in html
    assert options(html) == offered  # never Picked Up, never the current status
    assert "Reason for the override (staff only)" in html
    assert "Message to the customer (only when cancelling)" in html


def test_a_cancelled_order_offers_no_override(owner_client):
    html = page(owner_client, OrderFactory(status=S.CANCELLED))
    assert 'id="override-closed"' in html
    assert 'id="override-button"' not in html
    assert "can't be overridden" in html


@pytest.mark.parametrize("status", [S.PLACED, S.PREPARING, S.READY])
def test_the_cancel_and_override_forms_never_share_an_id(owner_client, status):
    """Both forms have a reason field. A shared id would point the override's
    label (and its help and error text) at the cancel form's box (Phase 18).
    """
    order = OrderFactory(status=status)
    html = page(owner_client, order)
    assert 'id="cancel-button"' in html and 'id="override-button"' in html
    ids = re.findall(r'\sid="([^"]+)"', html)
    assert [i for i in ids if ids.count(i) > 1] == []
    assert '<label for="id_reason"' in html
    assert '<label for="id_override_reason"' in html
    assert 'aria-describedby="id_override_reason_helptext" id="id_override_reason"' in html
    assert 'name="reason"' in html  # the posted name is unchanged

    # The same after a form error, when the override form is shown again with its message.
    response = owner_client.post(override_url(order), {"status": status, "new_status": ""})
    html = response.content.decode()
    assert "Choose the status to move this order to." in html
    ids = re.findall(r'\sid="([^"]+)"', html)
    assert [i for i in ids if ids.count(i) > 1] == []


@pytest.mark.parametrize("status", list(S))
def test_plain_staff_never_see_the_override(client, status):
    client.force_login(StaffFactory())
    html = page(client, OrderFactory(status=status))
    assert 'id="override-panel"' not in html
    assert "order_override" not in html and "/override/" not in html


def test_the_history_marks_an_override_and_never_shows_the_code(owner_client, owner):
    order = OrderFactory(status=S.READY, pickup_code="K7F29Q")
    change = change_status(order, S.PLACED, actor=Actor.OVERRIDE, user=owner, reason=INTERNAL)
    html = page(owner_client, order)
    assert f'id="override-badge-{change.pk}"' in html
    assert ">Override<" in html
    assert f'{owner.get_full_name()} <span class="text-muted">(superuser)</span>' in html
    assert INTERNAL in html
    assert "K7F29Q" not in html and "K7F-29Q" not in html


# --- Posting -----------------------------------------------------------------------------


def test_a_successful_override_says_so(owner_client):
    order = OrderFactory(status=S.READY)
    response = owner_client.post(
        override_url(order), {"status": S.READY, "new_status": S.PREPARING, "reason": INTERNAL}
    )
    assert response.status_code == 302
    assert response.url == detail(order)
    html = owner_client.get(response.url).content.decode()
    assert f"Override saved. Order {order} is now Preparing" in html


def test_a_cancel_override_through_the_page_keeps_the_reason_from_the_customer(owner_client):
    product = ProductFactory(stock=1)
    order = OrderFactory(status=S.PICKED_UP)
    OrderLineFactory(order=order, product=product, quantity=2)
    owner_client.post(
        override_url(order),
        {"status": S.PICKED_UP, "new_status": S.CANCELLED, "reason": INTERNAL},
    )
    product.refresh_from_db()
    assert product.stock == 3

    customer = Client()
    customer.force_login(order.user)
    html = customer.get(reverse("orders:detail", args=[order.order_number])).content.decode()
    assert "Cancelled by store" in html
    assert INTERNAL not in html
    assert "Reason:" not in html


def test_a_cancel_override_shows_the_customer_message(owner_client):
    order = OrderFactory(status=S.READY)
    owner_client.post(
        override_url(order),
        {
            "status": S.READY,
            "new_status": S.CANCELLED,
            "reason": INTERNAL,
            "customer_message": "Sorry, we sold out.",
        },
    )
    customer = Client()
    customer.force_login(order.user)
    html = customer.get(reverse("orders:detail", args=[order.order_number])).content.decode()
    assert "Cancelled by store: Sorry, we sold out." in html
    assert INTERNAL not in html


def test_a_customer_message_without_a_cancel_is_a_form_error(owner_client):
    order = OrderFactory(status=S.READY)
    response = owner_client.post(
        override_url(order),
        {
            "status": S.READY,
            "new_status": S.PLACED,
            "reason": INTERNAL,
            "customer_message": "Hi",
        },
    )
    assert response.status_code == 200
    assert "only sent when cancelling" in response.content.decode()
    assert Order.objects.get(pk=order.pk).status == S.READY


def test_a_missing_target_is_a_form_error(owner_client):
    order = OrderFactory(status=S.READY)
    response = owner_client.post(override_url(order), {"status": S.READY, "reason": INTERNAL})
    assert response.status_code == 200
    assert "Choose the status to move this order to." in response.content.decode()


@pytest.mark.parametrize(
    ("status", "target"),
    [(S.READY, S.PICKED_UP), (S.CANCELLED, S.PLACED), (S.PLACED, S.PLACED)],
)
def test_a_forged_move_is_refused_on_the_server(owner_client, status, target):
    order = OrderFactory(status=status)
    response = owner_client.post(
        override_url(order), {"status": status, "new_status": target, "reason": INTERNAL}
    )
    assert response.status_code == 302
    html = owner_client.get(response.url).content.decode()
    assert "Nothing was changed" in html
    assert Order.objects.get(pk=order.pk).status == status
    assert not OrderStatusChange.objects.filter(order=order).exists()


def test_a_stale_page_is_refused(owner_client):
    order = OrderFactory(status=S.PREPARING)
    change_status(order, S.READY, actor=Actor.STAFF, user=StaffFactory())
    response = owner_client.post(
        override_url(order), {"status": S.PREPARING, "new_status": S.PLACED, "reason": INTERNAL}
    )
    html = owner_client.get(response.url).content.decode()
    assert "has changed since you opened it: it is now Ready for Pick Up" in html
    assert Order.objects.get(pk=order.pk).status == S.READY


def test_a_missing_seen_status_is_out_of_date(owner_client):
    order = OrderFactory(status=S.READY)
    response = owner_client.post(override_url(order), {"new_status": S.PLACED, "reason": INTERNAL})
    html = owner_client.get(response.url).content.decode()
    assert "This page was out of date" in html
    assert Order.objects.get(pk=order.pk).status == S.READY


def test_an_unknown_order_is_404(owner_client):
    url = reverse("dashboard:order_override", args=["BUF-2026-99999"])
    assert owner_client.post(url, {"status": S.READY}).status_code == 404


def test_get_is_not_allowed(owner_client):
    assert owner_client.get(override_url(OrderFactory())).status_code == 405


def test_the_override_needs_csrf(owner):
    order = OrderFactory(status=S.READY)
    browser = Client(enforce_csrf_checks=True)
    browser.force_login(owner)
    post = {"status": S.READY, "new_status": S.PLACED, "reason": INTERNAL}
    assert browser.post(override_url(order), post).status_code == 403
    assert Order.objects.get(pk=order.pk).status == S.READY
