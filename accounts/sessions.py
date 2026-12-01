"""Ending every session that belongs to one user.

Sessions don't record their user in a column, so each live session is
decoded to find the user's. That needs a database-backed session engine
(``db``, the default, or ``cached_db``); ``accounts.checks`` refuses any other.

Deletion goes through the configured engine's ``SessionStore``, so a
``cached_db`` session is removed from the cache as well as the database.
"""

from importlib import import_module

from django.conf import settings
from django.contrib.auth import SESSION_KEY
from django.utils import timezone


def session_store_class():
    """The configured engine's ``SessionStore`` class."""
    return import_module(settings.SESSION_ENGINE).SessionStore


def uses_database_sessions() -> bool:
    """Whether the configured session engine keeps sessions in the database."""
    return hasattr(session_store_class(), "get_model_class")


def end_sessions(user) -> int:
    """Delete every unexpired session logged in as ``user``. Returns how many.

    Raises:
        RuntimeError: the session engine doesn't keep sessions in the
            database, so they can't be found (``accounts.checks`` reports
            this at start-up too).
    """
    if not uses_database_sessions():
        raise RuntimeError("Ending a user's sessions needs a database-backed session engine.")
    store_class = session_store_class()
    user_id = str(user.pk)
    ended = 0
    sessions = store_class.get_model_class().objects.filter(expire_date__gt=timezone.now())
    for session in sessions.iterator():
        if store_class().decode(session.session_data).get(SESSION_KEY) == user_id:
            store_class(session_key=session.session_key).delete()
            ended += 1
    return ended
