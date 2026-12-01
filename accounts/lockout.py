"""Login lockout glue for django-axes (settings in ``config/settings/base.py``).

5 failed logins lock that email for 15 minutes. Axes counts and locks; this
module tells it which email a request is for, and draws the page a locked-out
login gets.
"""

import math
from datetime import datetime, timedelta

from axes.attempts import get_cool_off_threshold
from axes.handlers.database import AxesDatabaseHandler
from axes.helpers import get_cool_off
from axes.models import AccessAttempt
from axes.utils import reset
from django.conf import settings
from django.db.models import Max
from django.http import HttpRequest, HttpResponse
from django.shortcuts import render
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme

from .models import normalize_email


class LockoutHandler(AxesDatabaseHandler):
    """Axes's database handler, with the lock ending at exactly 15 minutes.

    Axes counts a failure while it is 15 minutes old *or newer*, so the lock
    really lasted a moment past 15 minutes and the page said "1 minute" left
    at 15:00. Here a failure counts only while it is *less* than 15 minutes
    old, matching Axes's own clean-up, which deletes rows at exactly 15.
    """

    def get_user_attempts(self, request, credentials=None):
        threshold = get_cool_off_threshold(request)
        return [
            attempts.filter(attempt_time__gt=threshold)
            for attempts in self.filter_user_attempts(request, credentials)
        ]


def lockout_username(request: HttpRequest | None, credentials: dict | None) -> str | None:
    """Return the email Axes counts failures against, in its one stored form.

    Read from the login credentials when Axes has them, otherwise from the
    posted form. ``None`` when no email was given (Axes then records nothing).
    """
    data = credentials or getattr(request, "POST", None) or {}
    email = data.get(settings.AXES_USERNAME_FORM_FIELD)
    if email is None:
        return None
    return normalize_email(email)


def lockout_message(minutes: int) -> str:
    """The words a locked-out login sees, e.g. "Try again in 15 minutes."."""
    unit = "minute" if minutes == 1 else "minutes"
    return (
        "Too many failed login attempts, so logging in with this email is paused. "
        f"Try again in {minutes} {unit}."
    )


def minutes_left(email: str | None, *, now: datetime, cool_off: timedelta) -> int:
    """Whole minutes (rounded up, at least 1) until ``email``'s lock ends.

    The lock ends ``cool_off`` after the last counted failure.
    """
    last_failure = AccessAttempt.objects.filter(username=email).aggregate(last=Max("attempt_time"))[
        "last"
    ]
    if last_failure is None:
        return math.ceil(cool_off.total_seconds() / 60)
    seconds = (last_failure + cool_off - now).total_seconds()
    return max(1, math.ceil(seconds / 60))


def lockout_response(
    request: HttpRequest,
    original_response: HttpResponse | None = None,
    credentials: dict | None = None,
) -> HttpResponse:
    """Draw the login page with the lockout message (HTTP 429, "too many requests").

    The same page whether or not the email has an account, so the lockout
    reveals nothing about who is signed up.
    """
    # Imported here: accounts.forms imports the User model, which can't load
    # while Django reads settings.
    from .forms import EmailAuthenticationForm

    email = lockout_username(request, credentials)
    now = getattr(request, "axes_attempt_time", None) or timezone.now()
    minutes = minutes_left(email, now=now, cool_off=get_cool_off(request))
    next_url = request.POST.get("next", "")
    if not url_has_allowed_host_and_scheme(
        next_url, allowed_hosts={request.get_host()}, require_https=request.is_secure()
    ):
        next_url = ""
    context = {
        "form": EmailAuthenticationForm(request, initial={"username": email or ""}),
        "lockout_message": lockout_message(minutes),
        "next": next_url,
    }
    return render(request, "accounts/login.html", context, status=429)


def clear_lockout(email: str) -> int:
    """Forget every counted login failure for ``email``, ending any lock on it.

    Used after a completed password reset. Returns the number of records removed.
    """
    return reset(username=normalize_email(email))
