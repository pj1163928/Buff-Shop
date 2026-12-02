"""Account changes made from the dashboard.

* Disabling and enabling customer accounts (staff only). Each change, its
  audit row, and on a disable the session deletion and any order cancels,
  happen in one transaction: all of them or none.
* Adding staff accounts and removing staff rights (the superuser only). Each
  is logged to ``accounts.staff`` once saved: the action, the superuser's and
  the account's ids, and the time. Never an email, a name or a password.
"""

import logging
from dataclasses import dataclass, field
from datetime import datetime
from functools import partial

from django.contrib.auth import password_validation
from django.db import IntegrityError, transaction
from django.utils import timezone

from orders.models import Order, OrderStatus
from orders.services import change_status
from orders.transitions import Actor

from .models import (
    MAX_ACCOUNT_REASON_LENGTH,
    AccountAction,
    AccountStatusChange,
    User,
    normalize_email,
)
from .sessions import end_sessions


class AccountChangeRefused(Exception):
    """The account change isn't allowed. Nothing changed."""


class ProtectedAccount(AccountChangeRefused):
    """The account is the staff member's own, another staff member's, or the superuser's."""


class AccountUnchanged(AccountChangeRefused):
    """The account is already disabled (or already enabled). Nothing changed."""


@dataclass
class DisabledAccount:
    """What a disable did."""

    change: AccountStatusChange
    # The orders cancelled with it, oldest first (empty unless asked for).
    cancelled_orders: list[Order] = field(default_factory=list)
    sessions_ended: int = 0


def _clean_reason(reason: str) -> str:
    reason = (reason or "").strip()
    if not reason:
        raise ValueError("A reason is required.")
    if len(reason) > MAX_ACCOUNT_REASON_LENGTH:
        raise ValueError(f"The reason can't be longer than {MAX_ACCOUNT_REASON_LENGTH} characters.")
    return reason


def _check_staff(by: User) -> None:
    if not (by.is_active and by.is_staff):
        raise AccountChangeRefused("Only active staff can disable or enable accounts.")


def _check_customer(customer: User, by: User) -> None:
    if customer.pk == by.pk:
        raise ProtectedAccount("Staff can't disable or enable their own account.")
    if customer.is_staff or customer.is_superuser:
        raise ProtectedAccount("Only customer accounts can be disabled or enabled.")


def _set_active(customer: User, *, active: bool, by: User) -> None:
    """The conditional UPDATE: change ``is_active`` only if the account is still a
    customer's and isn't already ``active``. It reads the role from the database,
    not from ``customer``, so a copy that is out of date can't reach staff.
    """
    updated = (
        User.objects.customers()
        .exclude(pk=by.pk)
        .filter(pk=customer.pk, is_active=not active)
        .update(is_active=active)
    )
    if updated != 1:
        if not User.objects.customers().exclude(pk=by.pk).filter(pk=customer.pk).exists():
            raise ProtectedAccount("Only customer accounts can be disabled or enabled.")
        raise AccountUnchanged(
            f"{customer} is already {'enabled' if active else 'disabled'}. Nothing changed."
        )


def disable_customer(
    customer: User, *, by: User, reason: str, cancel_open_orders: bool = False
) -> DisabledAccount:
    """Disable ``customer``'s account, as staff member ``by``.

    In one transaction (all or nothing):

    1. a conditional UPDATE sets ``is_active`` to False, only if the account
       is an active customer, so a double click records one disable;
    2. one ``AccountStatusChange`` row: who, when, "disabled" and the reason;
    3. if ``cancel_open_orders``, each of the customer's open orders is
       cancelled through ``change_status()`` as a staff cancel with this
       reason (stock restored, order history written);
    4. every session the customer is logged in with is deleted.

    Being inactive also stops Django authenticating them on any request or
    login, so the disable holds even before the sessions are deleted.

    Args:
        customer: the account to disable. Its ``is_active`` is updated on success.
        by: the active staff member doing it.
        reason: why, trimmed, 1–200 characters. Recorded, and used as the
            cancel reason the customer sees on any cancelled order.
        cancel_open_orders: also cancel the customer's Placed, Preparing and
            Ready for Pick Up orders. Off unless staff tick the box.

    Returns:
        A ``DisabledAccount``: the audit row, the cancelled orders and how
        many sessions were ended.

    Raises:
        ProtectedAccount: ``customer`` is ``by``, staff, or the superuser.
        AccountUnchanged: the account is already disabled.
        AccountChangeRefused: ``by`` isn't active staff.
        ValueError: the reason is missing or too long.
        TransitionRefused: an order couldn't be cancelled. Nothing changed.
    """
    reason = _clean_reason(reason)
    _check_staff(by)
    _check_customer(customer, by)
    with transaction.atomic():
        _set_active(customer, active=False, by=by)
        change = AccountStatusChange.objects.create(
            user=customer, action=AccountAction.DISABLED, reason=reason, changed_by=by
        )
        cancelled = []
        if cancel_open_orders:
            for order in Order.objects.open().filter(user=customer).order_by("placed_at", "pk"):
                change_status(
                    order, OrderStatus.CANCELLED, actor=Actor.STAFF, user=by, reason=reason
                )
                cancelled.append(order)
        sessions_ended = end_sessions(customer)
    customer.is_active = False
    return DisabledAccount(change, cancelled, sessions_ended)


def enable_customer(customer: User, *, by: User, reason: str) -> AccountStatusChange:
    """Enable ``customer``'s disabled account again, as staff member ``by``.

    The conditional UPDATE and its ``AccountStatusChange`` row are saved
    together, in one transaction. Cancelled orders stay cancelled.

    Raises:
        ProtectedAccount: ``customer`` is ``by``, staff, or the superuser.
        AccountUnchanged: the account is already enabled.
        AccountChangeRefused: ``by`` isn't active staff.
        ValueError: the reason is missing or too long.
    """
    reason = _clean_reason(reason)
    _check_staff(by)
    _check_customer(customer, by)
    with transaction.atomic():
        _set_active(customer, active=True, by=by)
        change = AccountStatusChange.objects.create(
            user=customer, action=AccountAction.ENABLED, reason=reason, changed_by=by
        )
    customer.is_active = True
    return change


# --- Staff accounts (the superuser only) ---------------------------------------------

staff_logger = logging.getLogger("accounts.staff")


class StaffAction:
    """The ``action`` in a staff-management log line."""

    CREATED = "staff_created"
    REMOVED = "staff_removed"


class EmailInUse(AccountChangeRefused):
    """An account already has this email, so no new account was made and it wasn't changed."""


class NotStaff(AccountChangeRefused):
    """The account has no staff rights to remove. Nothing changed."""


def _check_superuser(by: User) -> None:
    if not (by.is_active and by.is_superuser):
        raise AccountChangeRefused("Only the superuser can add or remove staff.")


def _log_staff_change(action: str, *, by: User, account: User, at: datetime) -> None:
    """One structured log line: event, action, who, which account, when. Ids only."""
    fields = {"action": action, "actor_id": by.pk, "target_id": account.pk, "at": at.isoformat()}
    staff_logger.info(
        "staff_management action=%(action)s actor_id=%(actor_id)s "
        "target_id=%(target_id)s at=%(at)s",
        fields,
        extra={"event": "staff_management", **fields},
    )


def create_staff(*, email: str, first_name: str, last_name: str, password: str, by: User) -> User:
    """Add a new staff account (shop staff, never a superuser), as the superuser ``by``.

    A new account only: an email that already has an account, of any kind, is
    refused, so a customer's account can never be taken over or changed here.
    The password must pass the four password validators. Once saved, one
    ``staff_created`` line is logged.

    Args:
        email: the new account's login (stored trimmed and lowercased).
        first_name: required.
        last_name: required.
        password: the new account's password.
        by: the active superuser adding it.

    Returns:
        The new staff account: active, ``is_staff``, not ``is_superuser``.

    Raises:
        AccountChangeRefused: ``by`` isn't an active superuser.
        EmailInUse: an account already has this email. Nothing changed.
        ValueError: the email or a name is blank.
        django.core.exceptions.ValidationError: the password fails a validator.
    """
    _check_superuser(by)
    email = normalize_email(email)
    first_name, last_name = (first_name or "").strip(), (last_name or "").strip()
    if not (email and first_name and last_name):
        raise ValueError("An email, a first name and a last name are required.")
    password_validation.validate_password(
        password, User(email=email, first_name=first_name, last_name=last_name)
    )
    try:
        with transaction.atomic():
            # IMMEDIATE mode: the write lock is held from here, so no other
            # request can take the email between this check and the insert.
            if User.objects.filter(email=email).exists():
                raise EmailInUse("An account already has this email.")
            account = User.objects.create_user(
                email,
                password,
                first_name=first_name,
                last_name=last_name,
                is_staff=True,
                is_superuser=False,
            )
            transaction.on_commit(
                partial(
                    _log_staff_change,
                    StaffAction.CREATED,
                    by=by,
                    account=account,
                    at=timezone.now(),
                )
            )
    except IntegrityError as clash:
        # The unique email constraint: the second safeguard.
        raise EmailInUse("An account already has this email.") from clash
    return account


def remove_staff(member: User, *, by: User) -> None:
    """Remove ``member``'s staff rights, as the superuser ``by``.

    The account stays, active, as a customer account: its orders and its
    history as staff (status changes, stock changes, account changes) are
    all kept. From its next request it is refused by every dashboard page.
    Never the superuser's own rights or another superuser's. Once saved, one
    ``staff_removed`` line is logged.

    Raises:
        AccountChangeRefused: ``by`` isn't an active superuser.
        ProtectedAccount: ``member`` is ``by`` or a superuser. Nothing changed.
        NotStaff: ``member`` has no staff rights (already removed). Nothing changed.
    """
    _check_superuser(by)
    if member.pk == by.pk:
        raise ProtectedAccount("You can't remove your own staff rights.")
    with transaction.atomic():
        # A conditional UPDATE that reads the roles from the database, not from
        # ``member``: a copy that is out of date can't reach a superuser, and a
        # double click removes the rights once.
        updated = (
            User.objects.filter(pk=member.pk, is_staff=True, is_superuser=False)
            .exclude(pk=by.pk)
            .update(is_staff=False)
        )
        if updated != 1:
            if User.objects.filter(pk=member.pk, is_superuser=True).exists():
                raise ProtectedAccount("A superuser's rights can't be removed here.")
            raise NotStaff(f"{member} has no staff rights. Nothing changed.")
        transaction.on_commit(
            partial(
                _log_staff_change, StaffAction.REMOVED, by=by, account=member, at=timezone.now()
            )
        )
    member.is_staff = False
