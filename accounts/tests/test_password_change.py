"""Changing your password at /accounts/password/change/."""

import pytest
from django.test import Client
from django.urls import reverse

from accounts.tests.factories import DEFAULT_PASSWORD, UserFactory

pytestmark = pytest.mark.django_db

CHANGE = reverse("accounts:password_change")
PROFILE = reverse("accounts:profile")
NEW = "Prairie-Thunder-2026"


def _change(client, old=DEFAULT_PASSWORD, new=NEW, confirm=None):
    return client.post(
        CHANGE, {"old_password": old, "new_password1": new, "new_password2": confirm or new}
    )


@pytest.fixture
def user():
    return UserFactory(email="pat.morales@buffs.wtamu.edu", first_name="Pat", last_name="Morales")


def test_password_change_requires_login(client):
    response = client.get(CHANGE)
    assert response.status_code == 302
    assert response.url.startswith(reverse("accounts:login"))


def test_the_form_has_labelled_fields(client, user):
    client.force_login(user)
    html = client.get(CHANGE).content.decode()
    for name in ("old_password", "new_password1", "new_password2"):
        assert f'for="id_{name}"' in html
    assert 'autocomplete="current-password"' in html and 'autocomplete="new-password"' in html


def test_a_wrong_current_password_is_refused(client, user):
    client.force_login(user)
    response = _change(client, old="not-my-password")
    assert response.status_code == 200
    assert "old_password" in response.context["form"].errors
    user.refresh_from_db()
    assert user.check_password(DEFAULT_PASSWORD)


@pytest.mark.parametrize(
    ("new", "message"),
    [
        ("Ab-3x", "This password is too short. It must contain at least 8 characters."),
        ("password123", "This password is too common."),
        ("4471902385", "This password is entirely numeric."),
        ("patmorales", "The password is too similar to the"),
    ],
)
def test_the_four_password_rules_apply(client, user, new, message):
    client.force_login(user)
    response = _change(client, new=new)
    assert response.status_code == 200
    assert message in response.content.decode()
    user.refresh_from_db()
    assert user.check_password(DEFAULT_PASSWORD)


def test_mismatched_new_passwords_are_refused(client, user):
    client.force_login(user)
    response = _change(client, confirm=NEW + "x")
    assert response.status_code == 200
    assert "new_password2" in response.context["form"].errors


def test_this_session_stays_and_other_sessions_end(user):
    here, elsewhere = Client(), Client()
    here.force_login(user)
    elsewhere.force_login(user)

    response = _change(here)
    assert response.status_code == 302 and response.url == PROFILE

    page = here.get(PROFILE)
    assert page.status_code == 200
    assert "Your password has been changed." in page.content.decode()

    assert elsewhere.get(PROFILE).status_code == 302
    assert "_auth_user_id" not in elsewhere.session


def test_the_new_password_works_and_the_old_one_does_not(user):
    client = Client()
    client.force_login(user)
    _change(client)
    client.post(reverse("accounts:logout"))

    login = reverse("accounts:login")
    assert (
        Client().post(login, {"username": user.email, "password": DEFAULT_PASSWORD}).status_code
        == 200
    )
    assert Client().post(login, {"username": user.email, "password": NEW}).status_code == 302
