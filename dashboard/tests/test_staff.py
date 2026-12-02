"""The superuser's staff pages: list, add, remove (Phase 17).

The persistent access test already checks that every staff route refuses
anonymous users, customers and plain staff. The rules are tested in
``accounts/tests/test_staff_management.py``.
"""

import pytest
from django.test import Client
from django.urls import reverse

from accounts.models import User
from accounts.tests.factories import DEFAULT_PASSWORD, StaffFactory, SuperuserFactory, UserFactory

pytestmark = pytest.mark.django_db

STAFF_LIST = reverse("dashboard:staff_list")
STAFF_CREATE = reverse("dashboard:staff_create")
PASSWORD = "Stampede-Counter-26"
NEW = {
    "first_name": "Jamie",
    "last_name": "Rivera",
    "email": "jamie@buffshop.test",
    "password1": PASSWORD,
    "password2": PASSWORD,
}


def remove_url(user):
    return reverse("dashboard:staff_remove", args=[user.pk])


@pytest.fixture
def owner():
    return SuperuserFactory(first_name="Shop", last_name="Owner")


@pytest.fixture
def owner_client(client, owner):
    client.force_login(owner)
    return client


# --- Menu and list ---------------------------------------------------------------------


def test_the_staff_menu_link_is_for_the_superuser_only(client, owner):
    client.force_login(owner)
    assert f'href="{STAFF_LIST}"' in client.get(reverse("dashboard:home")).content.decode()
    client.force_login(StaffFactory())
    html = client.get(reverse("dashboard:home")).content.decode()
    assert f'href="{STAFF_LIST}"' not in html
    assert 'id="home-staff"' not in html


def test_the_list_shows_every_staff_account_and_no_customers(owner_client, owner):
    member = StaffFactory(first_name="Casey", last_name="Morgan")
    customer = UserFactory()
    html = owner_client.get(STAFF_LIST).content.decode()
    assert f'id="staff-{owner.pk}"' in html and "(you)" in html
    assert f'id="staff-{member.pk}"' in html
    assert f'id="staff-{customer.pk}"' not in html
    assert f'href="{remove_url(member)}"' in html
    # The superuser's own row has no remove link.
    assert f'href="{remove_url(owner)}"' not in html
    assert "Can't be removed here" in html
    assert 'aria-current="page"' in html


# --- Add -------------------------------------------------------------------------------


def test_adding_staff_makes_a_new_staff_account(owner_client):
    response = owner_client.post(STAFF_CREATE, NEW)
    assert response.status_code == 302
    assert response.url == STAFF_LIST
    account = User.objects.get(email="jamie@buffshop.test")
    assert (account.is_staff, account.is_superuser, account.is_active) == (True, False, True)
    html = owner_client.get(STAFF_LIST).content.decode()
    assert "Added Jamie Rivera as staff." in html

    # The new member can log in and reach the dashboard, but not the staff pages.
    member = Client()
    member.post(
        reverse("accounts:login"), {"username": "jamie@buffshop.test", "password": PASSWORD}
    )
    assert member.get(reverse("dashboard:home")).status_code == 200
    assert member.get(STAFF_LIST).status_code == 403


def test_the_add_form_shows_its_fields(owner_client):
    html = owner_client.get(STAFF_CREATE).content.decode()
    for name in ("first_name", "last_name", "email", "password1", "password2"):
        assert f'name="{name}"' in html


def test_an_email_in_use_is_refused_and_that_account_is_unchanged(owner_client):
    customer = UserFactory(email="pat@buffs.test", first_name="Pat")
    response = owner_client.post(STAFF_CREATE, NEW | {"email": "PAT@buffs.test"})
    assert response.status_code == 200
    assert "An account already has this email" in response.content.decode()
    customer.refresh_from_db()
    assert (customer.first_name, customer.is_staff) == ("Pat", False)
    assert customer.check_password(DEFAULT_PASSWORD)


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"password1": "short", "password2": "short"}, "too short"),
        ({"password2": "Different-Pass-26"}, "didn’t match"),
        ({"first_name": ""}, "This field is required."),
    ],
)
def test_form_errors_add_nobody(owner_client, change, message):
    response = owner_client.post(STAFF_CREATE, NEW | change)
    assert response.status_code == 200
    assert message in response.content.decode()
    assert not User.objects.filter(email="jamie@buffshop.test").exists()


def test_adding_needs_csrf(owner):
    browser = Client(enforce_csrf_checks=True)
    browser.force_login(owner)
    assert browser.post(STAFF_CREATE, NEW).status_code == 403
    assert not User.objects.filter(email="jamie@buffshop.test").exists()


# --- Remove ----------------------------------------------------------------------------


def test_the_remove_page_asks_first_and_changes_nothing(owner_client):
    member = StaffFactory(first_name="Casey")
    html = owner_client.get(remove_url(member)).content.decode()
    assert "Remove Casey's staff rights?" in html
    assert 'method="post"' in html
    assert User.objects.get(pk=member.pk).is_staff is True


def test_removing_staff_rights_takes_effect_on_their_next_request(owner_client):
    member = StaffFactory(first_name="Casey", last_name="Morgan")
    their_browser = Client()
    their_browser.force_login(member)
    assert their_browser.get(reverse("dashboard:home")).status_code == 200

    response = owner_client.post(remove_url(member))

    assert response.status_code == 302
    assert response.url == STAFF_LIST
    assert "Casey Morgan is no longer staff." in owner_client.get(STAFF_LIST).content.decode()
    assert their_browser.get(reverse("dashboard:home")).status_code == 403
    # Still a working account, now a customer.
    assert their_browser.get(reverse("orders:list")).status_code == 200


@pytest.mark.parametrize("method", ["get", "post"])
def test_the_superusers_own_and_other_superusers_are_404(owner_client, owner, method):
    for protected in (owner, SuperuserFactory()):
        assert getattr(owner_client, method)(remove_url(protected)).status_code == 404
        protected.refresh_from_db()
        assert (protected.is_staff, protected.is_superuser) == (True, True)


@pytest.mark.parametrize("method", ["get", "post"])
def test_an_account_without_staff_rights_goes_back_with_a_message(owner_client, method):
    customer = UserFactory(first_name="Pat", last_name="Lee")
    response = getattr(owner_client, method)(remove_url(customer))
    assert response.status_code == 302
    html = owner_client.get(STAFF_LIST).content.decode()
    assert "Pat Lee has no staff rights. Nothing was changed." in html


def test_a_double_click_removes_once(owner_client):
    member = StaffFactory()
    owner_client.post(remove_url(member))
    response = owner_client.post(remove_url(member))
    assert response.status_code == 302
    assert "has no staff rights" in owner_client.get(STAFF_LIST).content.decode()


def test_removing_needs_csrf(owner):
    member = StaffFactory()
    browser = Client(enforce_csrf_checks=True)
    browser.force_login(owner)
    assert browser.post(remove_url(member)).status_code == 403
    assert User.objects.get(pk=member.pk).is_staff is True


def test_an_unknown_account_is_404(owner_client):
    assert owner_client.get(reverse("dashboard:staff_remove", args=[999999])).status_code == 404
