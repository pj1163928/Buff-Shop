"""The staff customer pages: the list, one customer, and the disable and enable
pages. The three TDD rules are in ``test_customer_rules.py``; the service in
``accounts/tests/test_account_status.py``.
"""

import re

import pytest
from django.contrib.messages import get_messages
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from accounts.models import AccountAction, AccountStatusChange, User
from accounts.services import disable_customer
from accounts.tests.factories import StaffFactory, SuperuserFactory, UserFactory
from catalog.tests.factories import ProductFactory
from orders.models import Order, OrderStatus
from orders.services import TransitionRefused
from orders.tests.factories import OrderFactory, OrderLineFactory

pytestmark = pytest.mark.django_db

LIST = reverse("dashboard:customer_list")
REASON_REQUIRED = "Enter a reason. It is recorded in the account history."


def detail(user):
    return reverse("dashboard:customer_detail", args=[user.pk])


def disable(user):
    return reverse("dashboard:customer_disable", args=[user.pk])


def enable(user):
    return reverse("dashboard:customer_enable", args=[user.pk])


@pytest.fixture
def staff():
    return StaffFactory(first_name="Casey", last_name="Morgan")


@pytest.fixture
def staff_client(client, staff):
    client.force_login(staff)
    return client


def messages_of(response):
    return [str(m) for m in get_messages(response.wsgi_request)]


def text(response) -> str:
    return re.sub(r"\s+", " ", response.content.decode())


# --- The list ---------------------------------------------------------------------


def test_list_shows_customers_only_with_their_status_in_words(staff_client, staff):
    active = UserFactory(first_name="Alex", last_name="Rivera")
    disabled = UserFactory(first_name="Riley", last_name="Park")
    disable_customer(disabled, by=staff, reason="Abuse")
    other_staff = StaffFactory(first_name="Other", last_name="Staffer")
    owner = SuperuserFactory(first_name="Shop", last_name="Owner")

    response = staff_client.get(LIST)

    assert response.status_code == 200
    assert list(response.context["customers"]) == [disabled, active]  # by last name
    page = text(response)
    assert "<span>Active</span>" in page and "<span>Disabled</span>" in page
    for hidden in (staff, other_staff, owner):
        assert hidden.email not in page
    assert f'href="{detail(active)}"' in page


def test_list_counts_open_orders(staff_client):
    customer = UserFactory()
    for status in (OrderStatus.PLACED, OrderStatus.READY, OrderStatus.PICKED_UP):
        OrderFactory(user=customer, status=status)
    OrderFactory(user=customer, status=OrderStatus.CANCELLED)
    [row] = staff_client.get(LIST).context["customers"]
    assert row.open_order_count == 2


@pytest.mark.parametrize(
    ("q", "expected"),
    [
        ("riv", ["Rivera"]),
        ("ALEX", ["Rivera"]),
        ("@other.edu", ["Chen"]),
        ("sam chen", ["Chen"]),
        ("sam rivera", []),
        ("", ["Chen", "Rivera"]),
    ],
)
def test_list_search_by_name_or_email(staff_client, q, expected):
    UserFactory(first_name="Alex", last_name="Rivera", email="alex@buffs.edu")
    UserFactory(first_name="Sam", last_name="Chen", email="sam@other.edu")
    response = staff_client.get(LIST, {"q": q})
    assert [c.last_name for c in response.context["customers"]] == expected
    if not expected:
        assert f"No customers match “{q}”." in text(response)


def test_list_paginates_25_and_keeps_the_search(staff_client):
    for n in range(27):
        UserFactory(first_name="Pat", last_name=f"Smith{n:02}")
    response = staff_client.get(LIST, {"q": "pat"})
    assert len(response.context["customers"]) == 25
    assert "?q=pat&amp;page=2" in response.content.decode()
    assert len(staff_client.get(LIST, {"q": "pat", "page": 2}).context["customers"]) == 2


def test_list_has_no_customers_yet_message(staff_client):
    assert "There are no customer accounts yet." in text(staff_client.get(LIST))


def test_menu_has_customers_link_marked_current(staff_client):
    customer = UserFactory()
    for url in (LIST, detail(customer), disable(customer)):
        html = staff_client.get(url).content.decode()
        assert re.search(rf'href="{LIST}" class="dash-link" aria-current="page"', html)
    home = staff_client.get(reverse("dashboard:home")).content.decode()
    assert f'href="{LIST}"' in home
    assert not re.search(rf'href="{LIST}" class="dash-link" aria-current', home)


# --- One customer -----------------------------------------------------------------


def test_customer_page_shows_details_orders_and_history(staff_client, staff):
    customer = UserFactory(first_name="Jordan", last_name="Lee")
    product = ProductFactory(price="12.50")
    open_order = OrderFactory(user=customer, status=OrderStatus.PREPARING)
    OrderLineFactory(order=open_order, product=product, quantity=2)
    done = OrderFactory(user=customer, status=OrderStatus.PICKED_UP)
    disable_customer(customer, by=staff, reason="Abusive messages")

    response = staff_client.get(detail(customer))

    assert response.status_code == 200
    page = text(response)
    assert "Jordan Lee" in page and customer.email in page
    assert "<span>Disabled</span>" in page
    assert "This account is disabled: the customer can't log in." in page
    assert list(response.context["open_orders"]) == [open_order]
    assert set(response.context["recent_orders"]) == {open_order, done}
    assert "$25.00" in page
    assert f'href="{reverse("dashboard:order_detail", args=[open_order.order_number])}"' in page
    history = page.split('id="account-history"')[1]
    assert "Disabled" in history and "Casey Morgan" in history
    assert "Abusive messages" in history
    when = timezone.localtime(AccountStatusChange.objects.get().changed_at)
    assert when.strftime("%Y-%m-%d") in page  # the <time datetime>
    assert f'href="{enable(customer)}"' in page
    assert f'href="{disable(customer)}"' not in page


def test_active_customer_page_offers_disable_and_says_never_disabled(staff_client):
    customer = UserFactory()
    page = text(staff_client.get(detail(customer)))
    assert "<span>Active</span>" in page
    assert "This account has never been disabled." in page
    assert "No open orders." in page
    assert f'href="{disable(customer)}"' in page


def test_customer_page_shows_only_the_ten_newest_orders(staff_client):
    customer = UserFactory()
    for _ in range(12):
        OrderFactory(user=customer, status=OrderStatus.PICKED_UP)
    response = staff_client.get(detail(customer))
    assert len(response.context["recent_orders"]) == 10
    assert "The newest 10 of 12 orders." in text(response)


@pytest.mark.parametrize("route", [detail, disable, enable])
def test_staff_superuser_self_and_unknown_ids_are_404(staff_client, staff, route):
    for account in (staff, StaffFactory(), SuperuserFactory()):
        assert staff_client.get(route(account)).status_code == 404
    assert staff_client.get(route(User(pk=99_999))).status_code == 404


def test_enable_is_refused_for_protected_accounts_too(staff_client, staff):
    other = StaffFactory(is_active=False)
    response = staff_client.post(enable(other), {"reason": "Bring them back"})
    assert response.status_code == 404
    assert User.objects.get(pk=other.pk).is_active is False
    assert not AccountStatusChange.objects.exists()


# --- Disable ----------------------------------------------------------------------


def test_disable_page_lists_open_orders_with_an_unticked_box(staff_client):
    customer = UserFactory()
    placed = OrderFactory(user=customer)
    ready = OrderFactory(user=customer, status=OrderStatus.READY)
    OrderFactory(user=customer, status=OrderStatus.PICKED_UP)

    response = staff_client.get(disable(customer))

    assert response.status_code == 200
    assert list(response.context["open_orders"]) == [placed, ready]
    html = response.content.decode()
    box = re.search(r"<input[^>]*name=\"cancel_open_orders\"[^>]*>", html).group(0)
    assert 'type="checkbox"' in box and "checked" not in box
    assert '<label for="id_cancel_open_orders"' in html
    assert '<label for="id_reason"' in html
    assert "Open orders (2)" in text(response)
    assert "Disabling doesn't cancel these unless you tick the box." in text(response)


def test_disable_page_without_open_orders_has_no_box(staff_client):
    customer = UserFactory()
    response = staff_client.get(disable(customer))
    assert "This customer has no open orders." in text(response)
    assert 'name="cancel_open_orders"' not in response.content.decode()


@pytest.mark.parametrize(
    ("reason", "message"),
    [
        ("", REASON_REQUIRED),
        ("   ", REASON_REQUIRED),
        ("x" * 201, "Ensure this value has at most 200 characters (it has 201)."),
    ],
)
def test_disable_without_a_good_reason_changes_nothing(staff_client, reason, message):
    customer = UserFactory()
    order = OrderFactory(user=customer)
    response = staff_client.post(disable(customer), {"reason": reason, "cancel_open_orders": "on"})
    assert response.status_code == 200
    assert message in response.content.decode()
    assert 'aria-invalid="true"' in response.content.decode()
    assert User.objects.get(pk=customer.pk).is_active is True
    assert Order.objects.get(pk=order.pk).status == OrderStatus.PLACED
    assert not AccountStatusChange.objects.exists()


def test_disable_success_message_unticked(staff_client):
    customer = UserFactory(first_name="Sam", last_name="Chen")
    OrderFactory(user=customer)
    OrderFactory(user=customer, status=OrderStatus.PREPARING)
    response = staff_client.post(disable(customer), {"reason": "Abuse"})
    assert response.url == detail(customer)
    assert messages_of(response) == [
        "Sam Chen's account is disabled and they are logged out. 2 open orders left as they are."
    ]


def test_disable_success_message_ticked_names_each_order(staff_client):
    customer = UserFactory(first_name="Sam", last_name="Chen")
    order = OrderFactory(user=customer)
    response = staff_client.post(disable(customer), {"reason": "Fraud", "cancel_open_orders": "on"})
    assert messages_of(response) == [
        "Sam Chen's account is disabled and they are logged out. "
        f"1 open order cancelled, stock put back: {order.order_number}."
    ]


def test_disable_success_message_without_orders(staff_client):
    customer = UserFactory(first_name="Sam", last_name="Chen")
    response = staff_client.post(disable(customer), {"reason": "Abuse"})
    assert messages_of(response) == ["Sam Chen's account is disabled and they are logged out."]


def test_disabling_twice_records_once(staff_client):
    customer = UserFactory(first_name="Sam", last_name="Chen")
    staff_client.post(disable(customer), {"reason": "First"})
    response = staff_client.post(disable(customer), {"reason": "Second"})
    assert response.url == detail(customer)
    # The first post's message is still waiting (the redirect wasn't followed).
    assert messages_of(response)[-1:] == [
        "Sam Chen's account is already disabled. Nothing was changed."
    ]
    assert AccountStatusChange.objects.count() == 1


def test_disable_page_for_a_disabled_customer_goes_back(staff_client, staff):
    customer = UserFactory(first_name="Sam", last_name="Chen")
    disable_customer(customer, by=staff, reason="Abuse")
    response = staff_client.get(disable(customer))
    assert response.url == detail(customer)
    assert messages_of(response) == ["Sam Chen's account is already disabled. Nothing was changed."]


def test_a_cancel_that_fails_shows_an_error_and_changes_nothing(staff_client, monkeypatch):
    customer = UserFactory()
    OrderFactory(user=customer)

    def refuse(*args, **kwargs):
        raise TransitionRefused("Order BUF-2026-90000 has changed.")

    monkeypatch.setattr("accounts.services.change_status", refuse)
    response = staff_client.post(disable(customer), {"reason": "Fraud", "cancel_open_orders": "on"})
    assert response.url == detail(customer)
    assert messages_of(response) == ["Nothing was changed: Order BUF-2026-90000 has changed."]
    assert User.objects.get(pk=customer.pk).is_active is True
    assert not AccountStatusChange.objects.exists()


def test_disabled_customer_sees_store_reason_on_cancelled_order(staff_client):
    customer = UserFactory()
    order = OrderFactory(user=customer)
    staff_client.post(disable(customer), {"reason": "Fraud", "cancel_open_orders": "on"})
    order.refresh_from_db()
    assert order.cancellation_display == "Cancelled by store: Fraud"


# --- Enable -----------------------------------------------------------------------


def test_enable_page_and_success(staff_client, staff):
    customer = UserFactory(first_name="Riley", last_name="Park")
    disable_customer(customer, by=staff, reason="Abuse")

    page = staff_client.get(enable(customer))
    assert page.status_code == 200
    assert "Reason for enabling" in text(page)
    assert 'name="cancel_open_orders"' not in page.content.decode()

    response = staff_client.post(enable(customer), {"reason": "Apologised"})
    assert response.url == detail(customer)
    assert messages_of(response) == ["Riley Park's account is enabled. They can log in again."]
    assert User.objects.get(pk=customer.pk).is_active is True
    latest = AccountStatusChange.objects.first()
    assert (latest.action, latest.reason, latest.changed_by) == (
        AccountAction.ENABLED,
        "Apologised",
        staff,
    )


def test_enable_needs_a_reason(staff_client, staff):
    customer = UserFactory()
    disable_customer(customer, by=staff, reason="Abuse")
    response = staff_client.post(enable(customer), {"reason": " "})
    assert response.status_code == 200
    assert REASON_REQUIRED in response.content.decode()
    assert User.objects.get(pk=customer.pk).is_active is False
    assert AccountStatusChange.objects.count() == 1


def test_enable_page_for_an_active_customer_goes_back(staff_client):
    customer = UserFactory(first_name="Sam", last_name="Chen")
    for response in (
        staff_client.get(enable(customer)),
        staff_client.post(enable(customer), {"reason": "Again"}),
    ):
        assert response.url == detail(customer)
        assert messages_of(response)[-1:] == [
            "Sam Chen's account is already enabled. Nothing was changed."
        ]
    assert not AccountStatusChange.objects.exists()


def test_forms_need_csrf(staff):
    customer = UserFactory()
    browser = Client(enforce_csrf_checks=True)
    browser.force_login(staff)
    assert browser.post(disable(customer), {"reason": "Abuse"}).status_code == 403
    assert User.objects.get(pk=customer.pk).is_active is True
