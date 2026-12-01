"""Login lockout details beyond the two TDD rules (see ``test_lockout_rules.py``)."""

import logging
import re
from datetime import timedelta

import pytest
from axes.models import AccessAttempt
from django.conf import settings
from django.test import Client, RequestFactory
from django.urls import reverse
from django.utils import timezone

from accounts.lockout import clear_lockout, lockout_message, lockout_username, minutes_left
from accounts.tests.factories import DEFAULT_PASSWORD, UserFactory

pytestmark = pytest.mark.django_db

LOGIN = reverse("accounts:login")
GENERIC_ERROR = "The email or password is incorrect. Please try again."
LOCKED = "Try again in 15 minutes."
WRONG = "Secret-Guess-4471"


def _login(client, email, password=DEFAULT_PASSWORD, **extra):
    data = {"username": email, "password": password, **extra.pop("data", {})}
    return client.post(LOGIN, data, **extra)


def _fail(client, email, times=5, **extra):
    response = None
    for _ in range(times):
        response = _login(client, email, WRONG, **extra)
    return response


def test_axes_is_configured_for_the_email_login_field():
    assert "axes" in settings.INSTALLED_APPS
    assert settings.MIDDLEWARE[-1] == "axes.middleware.AxesMiddleware"
    assert settings.AUTHENTICATION_BACKENDS[0] == "axes.backends.AxesStandaloneBackend"
    assert settings.AXES_USERNAME_FORM_FIELD == "username"  # the login form's email field
    assert settings.AXES_LOCKOUT_PARAMETERS == ["username"]  # never the IP address
    assert settings.AXES_FAILURE_LIMIT == 5
    assert timedelta(minutes=15) == settings.AXES_COOLOFF_TIME


def test_an_unknown_email_is_locked_exactly_like_a_real_one():
    UserFactory(email="real@buffs.wtamu.edu")
    real = _fail(Client(), "real@buffs.wtamu.edu")
    unknown = _fail(Client(), "nobody@buffs.wtamu.edu")

    assert real.status_code == unknown.status_code == 429
    assert real.context["lockout_message"] == unknown.context["lockout_message"]

    # The pages are identical apart from the email typed and the CSRF tokens.
    def page(response, email):
        html = response.content.decode().replace(email, "EMAIL")
        return re.sub(r"[A-Za-z0-9]{32,}", "TOKEN", html)

    assert page(real, "real@buffs.wtamu.edu") == page(unknown, "nobody@buffs.wtamu.edu")


def test_the_lock_follows_the_email_to_another_browser_and_ip_address():
    user = UserFactory()
    _fail(Client(), user.email, REMOTE_ADDR="10.0.0.1")

    elsewhere = Client()
    response = _login(elsewhere, user.email, REMOTE_ADDR="192.168.5.9")
    assert response.status_code == 429
    assert "_auth_user_id" not in elsewhere.session


def test_email_case_and_spaces_share_one_count():
    UserFactory(email="pat@buffs.wtamu.edu")
    client = Client()
    for typed in ["PAT@buffs.wtamu.edu", " pat@BUFFS.wtamu.edu ", "Pat@Buffs.WTAMU.edu"]:
        _login(client, typed, WRONG)
    _fail(client, "pat@buffs.wtamu.edu", times=1)
    response = _login(client, "PAT@BUFFS.WTAMU.EDU", WRONG)

    assert LOCKED in response.content.decode()
    usernames = set(AccessAttempt.objects.values_list("username", flat=True))
    assert usernames == {"pat@buffs.wtamu.edu"}


def test_a_successful_login_clears_the_count():
    user = UserFactory()
    client = Client()
    _fail(client, user.email, times=4)
    assert _login(client, user.email).status_code == 302
    client.post(reverse("accounts:logout"))

    response = _fail(client, user.email, times=4)
    assert response.status_code == 200
    assert GENERIC_ERROR in response.content.decode()


def test_the_lockout_page_is_the_login_page_with_an_alert():
    user = UserFactory()
    html = _fail(Client(), user.email).content.decode()

    assert re.search(r'role="alert"[^>]*>\s*<p[^>]*>.*Try again in 15 minutes\.', html, re.S)
    assert GENERIC_ERROR not in html
    assert 'name="password"' in html and 'for="id_password"' in html
    assert f'value="{user.email}"' in html
    assert "Forgot your password?" in html


def test_the_lockout_page_keeps_a_safe_next_url_only():
    user = UserFactory()
    safe = _fail(Client(), user.email, data={"next": "/orders/"})
    assert safe.context["next"] == "/orders/"
    assert 'name="next" value="/orders/"' in safe.content.decode()

    other = UserFactory()
    unsafe = _fail(Client(), other.email, data={"next": "https://evil.example/"})
    assert unsafe.context["next"] == ""
    assert "evil.example" not in unsafe.content.decode()


def test_a_blank_email_is_never_counted():
    client = Client()
    for _ in range(6):
        response = client.post(LOGIN, {"username": "", "password": WRONG})
    assert response.status_code == 200
    assert not AccessAttempt.objects.exists()


def test_logs_never_show_the_email_or_password(caplog):
    user = UserFactory(email="private.person@buffs.wtamu.edu")
    caplog.set_level(logging.DEBUG)  # everything, including django-axes's debug lines
    _fail(Client(), user.email, times=6)

    assert "private.person" not in caplog.text
    assert WRONG not in caplog.text


def test_failed_attempts_store_no_password():
    user = UserFactory()
    _fail(Client(), user.email)
    attempt = AccessAttempt.objects.get()
    assert WRONG not in attempt.post_data
    assert attempt.username == user.email


def test_clear_lockout_unlocks_the_email():
    user = UserFactory(email="pat@buffs.wtamu.edu")
    _fail(Client(), user.email)

    assert clear_lockout("  PAT@buffs.wtamu.edu") == 1
    assert _login(Client(), user.email).status_code == 302


def test_lockout_message_wording():
    assert lockout_message(15) == (
        "Too many failed login attempts, so logging in with this email is paused. "
        "Try again in 15 minutes."
    )
    assert lockout_message(1).endswith("Try again in 1 minute.")


def test_minutes_left_without_a_record_is_the_whole_lock():
    assert minutes_left("nobody@x.edu", now=timezone.now(), cool_off=timedelta(minutes=15)) == 15


def test_lockout_username_reads_credentials_then_the_form():
    posted = RequestFactory().post(LOGIN, {"username": " PAT@x.edu "})
    assert lockout_username(posted, None) == "pat@x.edu"
    assert lockout_username(posted, {"username": "Sam@X.edu"}) == "sam@x.edu"
    assert lockout_username(RequestFactory().post(LOGIN, {}), None) is None
