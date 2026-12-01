import pytest
from django.urls import reverse

from accounts.models import AccountStatusChange, User
from accounts.services import disable_customer
from accounts.tests.factories import StaffFactory, SuperuserFactory, UserFactory

pytestmark = pytest.mark.django_db


def test_admin_add_user_normalises_email_and_blocks_case_duplicate(client):
    client.force_login(SuperuserFactory())
    url = reverse("admin:accounts_user_add")
    data = {
        "email": "New.Staff@WTAMU.edu",
        "first_name": "New",
        "last_name": "Staff",
        "usable_password": "true",
        "password1": "Canyon-Sunset-1910",
        "password2": "Canyon-Sunset-1910",
    }
    response = client.post(url, data)
    assert response.status_code == 302, response.context["adminform"].form.errors
    assert User.objects.filter(email="new.staff@wtamu.edu").exists()

    response = client.post(url, {**data, "email": "new.staff@wtamu.EDU"})
    assert response.status_code == 200
    assert User.objects.filter(email__iexact="new.staff@wtamu.edu").count() == 1


def test_admin_user_list_and_change_pages_load(client):
    client.force_login(SuperuserFactory())
    customer = UserFactory()
    assert client.get(reverse("admin:accounts_user_changelist")).status_code == 200
    change = reverse("admin:accounts_user_change", args=[customer.pk])
    assert client.get(change).status_code == 200


# --- Account history: view-only in /admin/ ------------------------------------------


@pytest.fixture
def account_change():
    return disable_customer(UserFactory(), by=StaffFactory(), reason="Repeated no-shows").change


def test_superuser_can_view_account_history_in_admin(client, account_change):
    client.force_login(SuperuserFactory())
    listing = client.get(reverse("admin:accounts_accountstatuschange_changelist"))
    assert listing.status_code == 200
    assert "Repeated no-shows" in listing.content.decode()
    assert "delete_selected" not in listing.content.decode()  # no bulk delete action
    detail = reverse("admin:accounts_accountstatuschange_change", args=[account_change.pk])
    assert client.get(detail).status_code == 200  # shown read-only


def test_account_history_cannot_be_added_changed_or_deleted_in_admin(client, account_change):
    client.force_login(SuperuserFactory())
    assert client.get(reverse("admin:accounts_accountstatuschange_add")).status_code == 403
    pk = account_change.pk
    delete_url = reverse("admin:accounts_accountstatuschange_delete", args=[pk])
    assert client.post(delete_url, {"post": "yes"}).status_code == 403
    change_url = reverse("admin:accounts_accountstatuschange_change", args=[pk])
    assert client.post(change_url, {"reason": "Edited"}).status_code == 403
    assert AccountStatusChange.objects.get(pk=pk).reason == "Repeated no-shows"


def test_admin_cannot_delete_a_user_with_account_history(client, account_change):
    client.force_login(SuperuserFactory())
    customer = account_change.user
    delete_url = reverse("admin:accounts_user_delete", args=[customer.pk])
    response = client.post(delete_url, {"post": "yes"})
    assert response.status_code == 200  # Django's "can't delete: protected" page
    assert User.objects.filter(pk=customer.pk).exists()
