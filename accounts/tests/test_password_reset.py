"""Django's password reset flow, by email (printed to the console in development)."""

import email.policy
import re

import pytest
from django.core.mail.backends.base import BaseEmailBackend
from django.test import Client
from django.urls import reverse

from accounts.emails import LongLinkEmail
from accounts.tests.factories import DEFAULT_PASSWORD, UserFactory

pytestmark = pytest.mark.django_db

LOGIN = reverse("accounts:login")
PROFILE = reverse("accounts:profile")
RESET = reverse("accounts:password_reset")
DONE = reverse("accounts:password_reset_done")
COMPLETE = reverse("accounts:password_reset_complete")
NEW = "Prairie-Thunder-2026"
SITE = "http://localhost:8000"


@pytest.fixture(autouse=True)
def site_url(settings):
    settings.SITE_URL = SITE


@pytest.fixture
def user():
    return UserFactory(email="pat@buffs.wtamu.edu", first_name="Pat")


def _link(message) -> str:
    """The reset link's path, from the email."""
    match = re.search(
        rf"{re.escape(SITE)}(/accounts/password/reset/[^/\s]+/[^/\s]+/)", message.body
    )
    assert match, message.body
    return match.group(1)


def _reset(client, mailoutbox, email, new=NEW):
    """Ask for a reset, follow the emailed link and set ``new``. Returns the last response."""
    client.post(RESET, {"email": email})
    path = _link(mailoutbox[-1])
    set_password_url = client.get(path).url  # Django swaps the token out of the URL
    return client.post(set_password_url, {"new_password1": new, "new_password2": new})


def _logs_in(email, password) -> bool:
    return Client().post(LOGIN, {"username": email, "password": password}).status_code == 302


def test_the_login_page_links_to_the_reset(client):
    assert f'href="{RESET}"' in client.get(LOGIN).content.decode()


def test_the_reset_form_has_a_labelled_email_field(client):
    html = client.get(RESET).content.decode()
    assert 'for="id_email"' in html and 'type="email"' in html


def test_a_known_email_gets_one_reset_email(client, mailoutbox, user):
    response = client.post(RESET, {"email": "pat@buffs.wtamu.edu"})

    assert response.status_code == 302 and response.url == DONE
    assert len(mailoutbox) == 1
    message = mailoutbox[0]
    assert message.to == ["pat@buffs.wtamu.edu"]
    assert message.subject == "Reset your Buff Shop password"
    assert "Hi Pat," in message.body
    assert _link(message).startswith("/accounts/password/reset/")
    assert all(len(line) <= 78 for line in message.body.splitlines() if SITE not in line)


def test_an_unknown_email_sees_the_same_message_and_gets_no_email(client, mailoutbox, user):
    known = client.post(RESET, {"email": "pat@buffs.wtamu.edu"}, follow=True)
    unknown = client.post(RESET, {"email": "nobody@buffs.wtamu.edu"}, follow=True)

    assert known.redirect_chain == unknown.redirect_chain == [(DONE, 302)]
    assert "If an account uses that email" in unknown.content.decode()

    # Identical apart from the CSRF tokens, which Django masks differently each time.
    def page(response):
        return re.sub(r"[A-Za-z0-9]{32,}", "TOKEN", response.content.decode())

    assert page(known) == page(unknown)
    assert len(mailoutbox) == 1


def test_the_reset_ignores_email_case(client, mailoutbox, user):
    client.post(RESET, {"email": "  PAT@Buffs.WTAMU.edu "})
    assert [m.to for m in mailoutbox] == [["pat@buffs.wtamu.edu"]]


def test_the_link_sets_a_new_password_and_works_only_once(client, mailoutbox, user):
    response = _reset(client, mailoutbox, user.email)
    assert response.status_code == 302 and response.url == COMPLETE
    assert "Password changed" in client.get(COMPLETE).content.decode()
    assert _logs_in(user.email, NEW)
    assert not _logs_in(user.email, DEFAULT_PASSWORD)

    # The same link again: refused, and the password stays the new one.
    again = Client().get(_link(mailoutbox[0]), follow=True)
    html = again.content.decode()
    assert "This link doesn't work" in html and "already been used" in html
    assert 'name="new_password1"' not in html


def test_a_completed_reset_does_not_log_the_user_in(client, mailoutbox, user):
    _reset(client, mailoutbox, user.email)
    assert "_auth_user_id" not in client.session


def test_a_reset_ends_every_old_session(mailoutbox, user):
    old_session = Client()
    old_session.force_login(user)
    assert old_session.get(PROFILE).status_code == 200

    _reset(Client(), mailoutbox, user.email)

    assert old_session.get(PROFILE).status_code == 302
    assert "_auth_user_id" not in old_session.session


def test_a_reset_clears_the_lockout_on_that_email(mailoutbox, user):
    locked = Client()
    for _ in range(5):
        locked.post(LOGIN, {"username": user.email, "password": "wrong-guess"})
    assert (
        locked.post(LOGIN, {"username": user.email, "password": DEFAULT_PASSWORD}).status_code
        == 429
    )

    _reset(Client(), mailoutbox, user.email)

    assert _logs_in(user.email, NEW)


def test_the_new_password_must_follow_the_rules(client, mailoutbox, user):
    response = _reset(client, mailoutbox, user.email, new="4471902385")
    assert response.status_code == 200
    assert "This password is entirely numeric." in response.content.decode()
    user.refresh_from_db()
    assert user.check_password(DEFAULT_PASSWORD)


def test_development_prints_a_readable_reset_email(client, settings, capsys, user):
    from config.settings import dev

    settings.MAILERS = dev.MAILERS  # the console backend, as in development
    client.post(RESET, {"email": user.email})
    printed = capsys.readouterr().out

    assert "Subject: Reset your Buff Shop password" in printed
    # The whole link on one line, so it can be copied from the terminal.
    assert re.search(rf"^{re.escape(SITE)}/accounts/password/reset/\S+/\S+/$", printed, re.M)


class FailingMailBackend(BaseEmailBackend):
    """A mail server that is down."""

    def send_messages(self, email_messages):
        raise ConnectionRefusedError("mail server down")


def test_a_mail_failure_shows_the_same_page_and_is_logged(client, settings, caplog, user):
    settings.MAILERS = {"default": {"BACKEND": f"{__name__}.FailingMailBackend"}}
    response = client.post(RESET, {"email": user.email})

    assert response.status_code == 302 and response.url == DONE
    assert f"Couldn't send the password reset email to user {user.pk}" in caplog.text
    assert user.email not in caplog.text


@pytest.mark.parametrize("policy", [email.policy.default, email.policy.SMTP])
def test_a_long_link_is_sent_as_plain_text(policy):
    link = "https://shop.example.edu/accounts/password/reset/" + "x" * 60 + "/"
    message = LongLinkEmail("Subject", f"Hi Pat,\n\n{link}\n", "a@x.edu", ["b@x.edu"])
    built = message.message(policy=policy)

    assert built["Content-Transfer-Encoding"] in ("7bit", "8bit")
    assert link in built.as_string()
