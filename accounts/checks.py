"""System checks for the accounts app."""

from django.core import checks

from .sessions import uses_database_sessions


@checks.register(checks.Tags.security)
def check_session_engine(app_configs=None, **kwargs) -> list[checks.CheckMessage]:
    """Disabling a customer ends their sessions, which needs database sessions."""
    if uses_database_sessions():
        return []
    return [
        checks.Error(
            "SESSION_ENGINE must keep sessions in the database "
            "(django.contrib.sessions.backends.db or cached_db).",
            hint="Disabling a customer must find and delete their sessions.",
            id="accounts.E001",
        )
    ]
