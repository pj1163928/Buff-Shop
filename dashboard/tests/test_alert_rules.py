"""The three Phase 15 TDD rules for the staff alert pop-up.

They drive the real pages, as staff would: the dashboard page draws the
pop-up, its Dismiss and Snooze forms are posted with what the page showed,
and the 30-second poll (asked without a snapshot, so it always answers)
says what is shown now. A controllable clock replaces ``timezone.now``.

Everything else about the pop-up is in ``test_alerts.py``.
"""

import re
from datetime import UTC, datetime, timedelta

import pytest
from django.urls import reverse

from accounts.tests.factories import StaffFactory
from catalog.tests.factories import ProductFactory
from orders.tests.factories import OrderFactory

pytestmark = pytest.mark.django_db

HOME = reverse("dashboard:home")
POLL = reverse("dashboard:alerts")
DISMISS = reverse("dashboard:alerts_dismiss")
SNOOZE = reverse("dashboard:alerts_snooze")


class Clock:
    """A ``timezone.now`` that only moves when the test moves it."""

    def __init__(self, now: datetime):
        self.now = now

    def __call__(self) -> datetime:
        return self.now

    def advance(self, **kwargs) -> None:
        self.now += timedelta(**kwargs)


@pytest.fixture
def clock(monkeypatch):
    # 10:00 in the shop (America/Chicago), well away from midnight.
    clock = Clock(datetime(2026, 12, 1, 16, 0, tzinfo=UTC))
    monkeypatch.setattr("django.utils.timezone.now", clock)
    return clock


@pytest.fixture
def staff_client(client):
    client.force_login(StaffFactory(is_superuser=False))
    return client


def alert_html(client) -> str:
    """What the pop-up shows now, from its poll."""
    response = client.get(POLL, HTTP_HX_REQUEST="true")
    assert response.status_code == 200
    return response.content.decode()


def is_shown(html: str) -> bool:
    return 'data-alert="visible"' in html


def press(client, form_id: str) -> None:
    """Press a pop-up button on the dashboard page, posting what that page showed."""
    page = client.get(HOME).content.decode()
    form = re.search(
        rf'<form method="post" action="([^"]+)"(?:(?!</form>).)*id="{form_id}"', page, re.S
    )
    assert form, f"the page has no {form_id} button"
    fields = dict(re.findall(r'<input type="hidden" name="(\w+)" value="([^"]*)"', form.group(0)))
    response = client.post(form.group(1), fields)
    assert response.status_code == 302


def make_low_stock_product():
    return ProductFactory(stock=2, low_stock_threshold=5)


@pytest.mark.parametrize("rise", [OrderFactory, make_low_stock_product], ids=["order", "low_stock"])
def test_dismissed_alert_returns_when_count_rises(staff_client, clock, rise):
    for _ in range(3):
        OrderFactory()
    make_low_stock_product()
    assert "3 new orders" in alert_html(staff_client)

    press(staff_client, "alert-dismiss")
    assert not is_shown(alert_html(staff_client))

    rise()  # no time passes
    html = alert_html(staff_client)
    assert is_shown(html)
    assert ("4 new orders" in html) if rise is OrderFactory else ("2 low stock" in html)


def test_dismissed_alert_returns_after_15_minutes(staff_client, clock):
    for _ in range(3):
        OrderFactory()
    press(staff_client, "alert-dismiss")

    clock.advance(minutes=14, seconds=59)  # counts unchanged
    assert not is_shown(alert_html(staff_client))

    clock.advance(seconds=1)  # exactly 15 minutes, and the 3 orders are still waiting
    html = alert_html(staff_client)
    assert is_shown(html)
    assert "3 new orders" in html


def menu_order_count(client) -> str:
    """The dashboard menu's "Orders (N)" on the order list page."""
    page = client.get(reverse("dashboard:order_list")).content.decode()
    return re.search(r'<span id="placed-order-count">(\d+)</span>', page).group(1)


def test_snooze_hides_alert_until_it_ends(staff_client, clock):
    for _ in range(3):
        OrderFactory()
    press(staff_client, "alert-snooze-hour")

    OrderFactory()  # a new order arrives during the snooze
    clock.advance(minutes=59, seconds=59)
    assert not is_shown(alert_html(staff_client))
    assert menu_order_count(staff_client) == "4"  # the menu count always shows

    clock.advance(seconds=1)  # the hour is up
    html = alert_html(staff_client)
    assert is_shown(html)
    assert "4 new orders" in html
    assert menu_order_count(staff_client) == "4"
