from django.conf import settings
from django.contrib.auth.models import AbstractUser, BaseUserManager
from django.db import models
from django.db.models.functions import Lower
from django.utils import timezone

from stock.models import ImmutableHistoryError


def normalize_email(email: str | None) -> str:
    """Return ``email`` trimmed and fully lowercased, the one stored form of an email.

    Every path that creates or changes a user (sign-up, login lookup, the
    manager, Django admin, the ORM) uses this, so ``Pat@WTAMU.edu`` and
    ``pat@wtamu.edu`` always mean the same account.
    """
    return (email or "").strip().lower()


class UserQuerySet(models.QuerySet):
    def customers(self) -> "UserQuerySet":
        """Customer accounts only: neither staff nor the superuser, active or not.

        Every staff page about customers looks accounts up through this, so
        staff and the superuser can never be reached there.
        """
        return self.filter(is_staff=False, is_superuser=False)


class UserManager(BaseUserManager.from_queryset(UserQuerySet)):
    """Manager for the email-login User. There is no username."""

    use_in_migrations = True

    def normalize_email(self, email: str | None) -> str:
        """Lowercase the whole address, not just the domain as Django does."""
        return normalize_email(email)

    def get_by_natural_key(self, username: str) -> "User":
        """Look a user up by email, ignoring case (used by authentication)."""
        return self.get(email=normalize_email(username))

    def _create_user(self, email: str, password: str | None, **extra_fields) -> "User":
        if not email:
            raise ValueError("An email address is required.")
        user = self.model(email=self.normalize_email(email), **extra_fields)
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_user(self, email: str, password: str | None = None, **extra_fields) -> "User":
        """Create a customer account (not staff, not superuser)."""
        extra_fields.setdefault("is_staff", False)
        extra_fields.setdefault("is_superuser", False)
        return self._create_user(email, password, **extra_fields)

    def create_superuser(self, email: str, password: str | None = None, **extra_fields) -> "User":
        """Create the superuser, who is also staff."""
        extra_fields.setdefault("is_staff", True)
        extra_fields.setdefault("is_superuser", True)
        if extra_fields["is_staff"] is not True:
            raise ValueError("A superuser must have is_staff=True.")
        if extra_fields["is_superuser"] is not True:
            raise ValueError("A superuser must have is_superuser=True.")
        return self._create_user(email, password, **extra_fields)


class User(AbstractUser):
    """A shop user. Email is the login; first and last name are required.

    ``is_staff`` means shop staff (dashboard access). ``is_superuser`` alone
    reaches overrides, staff management and Django admin.
    """

    username = None
    email = models.EmailField("email address", unique=True)
    first_name = models.CharField("first name", max_length=150)
    last_name = models.CharField("last name", max_length=150)

    USERNAME_FIELD = "email"
    EMAIL_FIELD = "email"
    REQUIRED_FIELDS = ["first_name", "last_name"]

    objects = UserManager()

    class Meta:
        verbose_name = "user"
        verbose_name_plural = "users"
        constraints = [
            # Second line of defence behind normalisation: the database itself
            # refuses two emails that differ only by case.
            models.UniqueConstraint(Lower("email"), name="accounts_user_email_ci_unique"),
        ]

    def __str__(self) -> str:
        return self.email

    # clean() is inherited: AbstractUser.clean() calls objects.normalize_email(),
    # so model forms (sign-up, admin) see the lowercased email before they check
    # uniqueness.

    def save(self, *args, **kwargs) -> None:
        """Normalise the email on every save, whichever code path made the change."""
        self.email = normalize_email(self.email)
        super().save(*args, **kwargs)


class AccountAction(models.TextChoices):
    """What a staff member did to a customer's account."""

    DISABLED = "disabled", "Disabled"
    ENABLED = "enabled", "Enabled"


# Reasons may also become an order's cancel reason, so they share its limit.
MAX_ACCOUNT_REASON_LENGTH = 200


class AccountStatusChangeQuerySet(models.QuerySet):
    """Read-only in bulk: ``update()``, ``bulk_update()`` and ``delete()`` refuse."""

    def update(self, **kwargs):
        raise ImmutableHistoryError("Account history can't be edited.")

    def bulk_update(self, objs, fields, batch_size=None):
        raise ImmutableHistoryError("Account history can't be edited.")

    def delete(self):
        raise ImmutableHistoryError("Account history can't be deleted.")


class AccountStatusChange(models.Model):
    """One disable or enable of a customer's account: who, when, which, and why.

    Written only by ``accounts.services``, in the same transaction as the
    change itself. Append-only, like stock and order history. Both people are
    PROTECT, so deleting either account can't erase the record.
    """

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="account_status_changes"
    )
    action = models.CharField(max_length=10, choices=AccountAction.choices)
    reason = models.CharField(max_length=MAX_ACCOUNT_REASON_LENGTH)
    changed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="account_status_changes_made",
    )
    changed_at = models.DateTimeField(default=timezone.now, editable=False)

    objects = AccountStatusChangeQuerySet.as_manager()

    class Meta:
        ordering = ["-changed_at", "-pk"]
        constraints = [
            models.CheckConstraint(
                condition=~models.Q(reason=""), name="accounts_status_change_has_reason"
            ),
            models.CheckConstraint(
                condition=~models.Q(user=models.F("changed_by")),
                name="accounts_status_change_not_self",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.user}: {self.get_action_display()}"

    def save(self, *args, **kwargs) -> None:
        """Insert only: an existing history row is never saved again."""
        if not self._state.adding:
            raise ImmutableHistoryError("Account history can't be edited.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ImmutableHistoryError("Account history can't be deleted.")
