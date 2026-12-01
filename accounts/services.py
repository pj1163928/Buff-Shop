"""Disabling and enabling customer accounts (staff only).

Each change, its audit row, and on a disable the session deletion and any
order cancels, happen in one transaction: all of them or none.
"""

from dataclasses import dataclass, field

from django.db import transaction

from orders.models import Order, OrderStatus
from orders.services import change_status
from orders.transitions import Actor

from .models import MAX_ACCOUNT_REASON_LENGTH, AccountAction, AccountStatusChange, User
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
