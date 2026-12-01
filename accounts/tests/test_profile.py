"""Editing your own name at /accounts/profile/."""

import pytest
from django.urls import reverse

from accounts.tests.factories import UserFactory

pytestmark = pytest.mark.django_db

PROFILE = reverse("accounts:profile")


@pytest.fixture
def user(client):
    user = UserFactory(email="pat@buffs.wtamu.edu", first_name="Pat", last_name="Morales")
    client.force_login(user)
    return user


def test_profile_requires_login(client):
    response = client.get(PROFILE)
    assert response.status_code == 302
    assert response.url == f"{reverse('accounts:login')}?next={PROFILE}"


def test_profile_shows_the_email_and_current_name(client, user):
    html = client.get(PROFILE).content.decode()
    assert "pat@buffs.wtamu.edu" in html
    assert 'value="Pat"' in html and 'value="Morales"' in html
    assert 'for="id_first_name"' in html and 'for="id_last_name"' in html
    assert 'autocomplete="given-name"' in html and 'autocomplete="family-name"' in html
    assert f'href="{reverse("accounts:password_change")}"' in html


def test_name_changes_save(client, user):
    response = client.post(PROFILE, {"first_name": " Patricia ", "last_name": "Morales-Diaz"})
    assert response.status_code == 302 and response.url == PROFILE

    user.refresh_from_db()
    assert (user.first_name, user.last_name) == ("Patricia", "Morales-Diaz")
    html = client.get(PROFILE).content.decode()
    assert "Your name has been saved." in html
    assert "Hi, Patricia" in html


@pytest.mark.parametrize("field", ["first_name", "last_name"])
@pytest.mark.parametrize("value", ["", "   "])
def test_both_names_stay_required(client, user, field, value):
    data = {"first_name": "Patricia", "last_name": "Diaz", field: value}
    response = client.post(PROFILE, data)

    assert response.status_code == 200
    assert response.context["form"].errors[field] == ["This field is required."]
    user.refresh_from_db()
    assert (user.first_name, user.last_name) == ("Pat", "Morales")
    # The header still greets them by their saved name, not the refused one.
    assert "Hi, Pat<" in response.content.decode()


def test_the_email_cannot_be_changed_here(client, user):
    client.post(PROFILE, {"first_name": "Pat", "last_name": "Morales", "email": "x@evil.example"})
    user.refresh_from_db()
    assert user.email == "pat@buffs.wtamu.edu"


def test_the_header_greeting_links_to_the_profile(client, user):
    html = client.get(reverse("catalog:index")).content.decode()
    assert f'href="{PROFILE}"' in html
    assert 'Hi, Pat<span class="sr-only">: your account</span>' in html
    assert 'aria-current="page"' in client.get(PROFILE).content.decode()
