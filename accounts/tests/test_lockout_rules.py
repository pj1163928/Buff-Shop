"""The two Phase 11 lockout rules, built test-first.

5 failed logins lock that email (not the IP address) for 15 minutes.
"""

from datetime import UTC, datetime, timedelta

import pytest
from django.test import Client
from django.urls import reverse

from accounts.tests.factories import DEFAULT_PASSWORD, UserFactory

pytestmark = pytest.mark.django_db

LOGIN = reverse("accounts:login")
GENERIC_ERROR = "The email or password is incorrect. Please try again."
LOCKED = "Try again in 15 minutes."
CAMPUS_IP = "10.20.30.40"


class Clock:
    """A controllable clock for Django and for django-axes."""

    def __init__(self):
        self.now = datetime(2026, 11, 30, 14, 0, tzinfo=UTC)

    def __call__(self):
        return self.now

    def advance(self, **kwargs):
        self.now += timedelta(**kwargs)


@pytest.fixture
def clock(monkeypatch):
    clock = Clock()
    monkeypatch.setattr("django.utils.timezone.now", clock)
    # django-axes imports now() by name, so its copies are patched too.
    monkeypatch.setattr("axes.handlers.proxy.now", clock)
    monkeypatch.setattr("axes.attempts.now", clock)
    return clock


def _login(client, email, password=DEFAULT_PASSWORD):
    return client.post(LOGIN, {"username": email, "password": password}, REMOTE_ADDR=CAMPUS_IP)


def test_five_failures_lock_that_email_only():
    customer_a = UserFactory(email="a@buffs.wtamu.edu")
    customer_b = UserFactory(email="b@buffs.wtamu.edu")
    a_browser = Client()

    failures = [_login(a_browser, customer_a.email, "not-the-password") for _ in range(5)]

    # The 4th failure is still an ordinary failed login; the 5th locks the email.
    assert GENERIC_ERROR in failures[3].content.decode()
    assert LOCKED not in failures[3].content.decode()
    assert LOCKED in failures[4].content.decode()

    # A 6th attempt with the right password is refused with the lockout message.
    sixth = _login(a_browser, customer_a.email)
    assert sixth.status_code == 429
    assert LOCKED in sixth.content.decode()
    assert "_auth_user_id" not in a_browser.session

    # Customer B, from the same IP address, still logs in.
    b_browser = Client()
    response = _login(b_browser, customer_b.email)
    assert response.status_code == 302
    assert int(b_browser.session["_auth_user_id"]) == customer_b.pk


def test_lockout_expires_after_15_minutes(clock):
    customer_a = UserFactory(email="a@buffs.wtamu.edu")
    browser = Client()
    for _ in range(5):
        _login(browser, customer_a.email, "not-the-password")

    # Trying again while locked doesn't restart the 15 minutes, and says how long is left.
    clock.advance(minutes=10)
    assert "Try again in 5 minutes." in _login(browser, customer_a.email).content.decode()
    clock.advance(minutes=4, seconds=59)
    still_locked = _login(browser, customer_a.email)
    assert still_locked.status_code == 429
    assert "Try again in 1 minute." in still_locked.content.decode()
    assert "_auth_user_id" not in browser.session

    # 15 minutes after the 5th failure, the right password logs them in.
    clock.advance(seconds=1)
    response = _login(browser, customer_a.email)
    assert response.status_code == 302
    assert int(browser.session["_auth_user_id"]) == customer_a.pk
