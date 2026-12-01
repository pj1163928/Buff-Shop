"""The three Phase 14 TDD rules for disabling customer accounts.

1. Staff can't disable themselves, other staff or the superuser.
2. Disabling ends the customer's sessions and blocks login.
3. Open orders are cancelled only when staff tick the box.
"""

import pytest
from django.conf import settings
from django.contrib.sessions.models import Session
from django.test import Client
from django.urls import reverse

from accounts.models import AccountStatusChange
from accounts.services import enable_customer
from accounts.tests.factories import DEFAULT_PASSWORD, StaffFactory, SuperuserFactory, UserFactory
from catalog.tests.factories import ProductFactory
from orders.models import Order, OrderStatus, OrderStatusChange
from orders.tests.factories import OrderFactory, OrderLineFactory
from stock.models import MovementKind, StockMovement

pytestmark = pytest.mark.django_db


@pytest.mark.parametrize("target", ["self", "other staff", "superuser"])
def test_staff_cannot_disable_protected_accounts(client, target):
    staff = StaffFactory()
    account = {
        "self": lambda: staff,
        "other staff": StaffFactory,
        "superuser": SuperuserFactory,
    }[target]()
    client.force_login(staff)

    response = client.post(
        reverse("dashboard:customer_disable", args=[account.pk]),
        {"reason": "Trying to lock them out"},
    )

    assert response.status_code == 404
    account.refresh_from_db()
    assert account.is_active
    assert not AccountStatusChange.objects.exists()


GENERIC_LOGIN_ERROR = "The email or password is incorrect. Please try again."


def test_disabling_ends_sessions_and_blocks_login(client):
    customer = UserFactory()
    # The customer logs in through the real login page, in their own browser.
    customer_browser = Client()
    login = {"username": customer.email, "password": DEFAULT_PASSWORD}
    assert customer_browser.post(reverse("accounts:login"), login).status_code == 302
    assert customer_browser.get(reverse("orders:list")).status_code == 200
    session_cookie = customer_browser.cookies[settings.SESSION_COOKIE_NAME].value

    client.force_login(StaffFactory())
    response = client.post(
        reverse("dashboard:customer_disable", args=[customer.pk]),
        {"reason": "Repeated no-shows"},
    )
    assert response.status_code == 302

    # Their next request is treated as logged out.
    response = customer_browser.get(reverse("orders:list"))
    assert response.status_code == 302
    assert response.url.startswith(reverse("accounts:login"))
    # The session itself is gone, so another browser holding the old cookie gets nothing.
    assert not Session.objects.filter(session_key=session_cookie).exists()
    other_browser = Client()
    other_browser.cookies[settings.SESSION_COOKIE_NAME] = session_cookie
    assert other_browser.get(reverse("orders:list")).status_code == 302

    # Logging in again fails with the same generic error as a wrong password.
    response = Client().post(reverse("accounts:login"), login)
    assert response.status_code == 200
    assert GENERIC_LOGIN_ERROR in response.content.decode()


def test_open_orders_cancelled_only_when_ticked(client):
    customer = UserFactory()
    product = ProductFactory(stock=10)
    placed = OrderFactory(user=customer, status=OrderStatus.PLACED)
    OrderLineFactory(order=placed, product=product, quantity=2)
    ready = OrderFactory(user=customer, status=OrderStatus.READY)
    OrderLineFactory(order=ready, product=product, quantity=3)
    collected = OrderFactory(user=customer, status=OrderStatus.PICKED_UP)
    OrderLineFactory(order=collected, product=product, quantity=1)
    staff = StaffFactory()
    client.force_login(staff)
    disable = reverse("dashboard:customer_disable", args=[customer.pk])

    def statuses():
        return [OrderStatus(o.status) for o in Order.objects.filter(pk__in=orders).order_by("pk")]

    orders = [placed.pk, ready.pk, collected.pk]

    # Unticked: the account is disabled, but every order stays as it was.
    response = client.post(disable, {"reason": "Abusive messages to staff"})
    assert response.status_code == 302
    customer.refresh_from_db()
    product.refresh_from_db()
    assert not customer.is_active
    assert statuses() == [OrderStatus.PLACED, OrderStatus.READY, OrderStatus.PICKED_UP]
    assert product.stock == 10
    assert not OrderStatusChange.objects.exists()
    assert not StockMovement.objects.exists()

    enable_customer(customer, by=staff, reason="Spoke to them; resolved")

    # Ticked: each open order is cancelled by the store with the disable reason,
    # and its stock comes back. The collected order is untouched.
    response = client.post(disable, {"reason": "Fraudulent orders", "cancel_open_orders": "on"})
    assert response.status_code == 302
    product.refresh_from_db()
    assert statuses() == [OrderStatus.CANCELLED, OrderStatus.CANCELLED, OrderStatus.PICKED_UP]
    for order in (placed, ready):
        order.refresh_from_db()
        assert order.cancellation_display == "Cancelled by store: Fraudulent orders"
        change = order.status_changes.get()
        assert (change.new_status, change.changed_by, change.reason) == (
            OrderStatus.CANCELLED,
            staff,
            "Fraudulent orders",
        )
    assert product.stock == 15
    restores = StockMovement.objects.filter(kind=MovementKind.CANCEL).order_by("order_id")
    assert [(m.order_id, m.change) for m in restores] == [(placed.pk, 2), (ready.pk, 3)]
