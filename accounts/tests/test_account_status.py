"""``accounts.services``: disabling and enabling customers, the account history,
and ending a user's sessions. The three TDD rules are in
``dashboard/tests/test_customer_rules.py``.
"""

from importlib import import_module
from unittest import mock

import pytest
from django.conf import settings
from django.contrib.auth import SESSION_KEY
from django.core.cache import cache
from django.core.management import call_command
from django.core.management.base import SystemCheckError
from django.db import IntegrityError, transaction
from django.db.models import ProtectedError

from accounts.checks import check_session_engine
from accounts.models import AccountAction, AccountStatusChange, User
from accounts.services import (
    AccountChangeRefused,
    AccountUnchanged,
    ProtectedAccount,
    disable_customer,
    enable_customer,
)
from accounts.sessions import end_sessions
from accounts.tests.factories import StaffFactory, SuperuserFactory, UserFactory
from catalog.tests.factories import ProductFactory
from orders import services as order_services
from orders.models import Order, OrderStatus, OrderStatusChange
from orders.tests.factories import OrderFactory, OrderLineFactory
from stock.models import ImmutableHistoryError, StockMovement

pytestmark = pytest.mark.django_db


@pytest.fixture
def staff():
    return StaffFactory()


@pytest.fixture
def customer():
    return UserFactory()


def make_session(user, engine=None) -> str:
    """A saved, logged-in session for ``user``; returns its key."""
    store = import_module(engine or settings.SESSION_ENGINE).SessionStore()
    store[SESSION_KEY] = str(user.pk)
    store.create()
    return store.session_key


def session_exists(key, engine=None) -> bool:
    return import_module(engine or settings.SESSION_ENGINE).SessionStore().exists(key)


# --- Disabling and enabling -------------------------------------------------------


def test_disable_records_who_when_what_and_why(customer, staff):
    result = disable_customer(customer, by=staff, reason="  Repeated no-shows  ")

    customer.refresh_from_db()
    assert customer.is_active is False
    change = AccountStatusChange.objects.get()
    assert result.change == change
    assert (change.user, change.action, change.reason, change.changed_by) == (
        customer,
        AccountAction.DISABLED,
        "Repeated no-shows",
        staff,
    )
    assert change.changed_at is not None
    assert result.cancelled_orders == []


def test_enable_records_its_own_row_and_lets_them_log_in(customer, staff):
    disable_customer(customer, by=staff, reason="Repeated no-shows")
    change = enable_customer(customer, by=staff, reason="Spoke to them")

    customer.refresh_from_db()
    assert customer.is_active is True
    assert change.action == AccountAction.ENABLED
    assert [c.action for c in customer.account_status_changes.all()] == [
        AccountAction.ENABLED,
        AccountAction.DISABLED,
    ]


@pytest.mark.parametrize("reason", ["", "   ", "x" * 201])
@pytest.mark.parametrize("action", [disable_customer, enable_customer])
def test_a_missing_or_long_reason_is_refused(customer, staff, reason, action):
    if action is enable_customer:
        User.objects.filter(pk=customer.pk).update(is_active=False)
    with pytest.raises(ValueError):
        action(customer, by=staff, reason=reason)
    # Unchanged: still active for a disable, still disabled for an enable.
    assert User.objects.get(pk=customer.pk).is_active is (action is disable_customer)
    assert not AccountStatusChange.objects.exists()


def test_a_200_character_reason_is_accepted(customer, staff):
    disable_customer(customer, by=staff, reason="x" * 200)
    assert len(AccountStatusChange.objects.get().reason) == 200


@pytest.mark.parametrize("action", [disable_customer, enable_customer])
def test_a_repeat_changes_nothing_and_writes_no_row(customer, staff, action):
    if action is enable_customer:
        with pytest.raises(AccountUnchanged):
            enable_customer(customer, by=staff, reason="Again")
        assert not AccountStatusChange.objects.exists()
        return
    disable_customer(customer, by=staff, reason="First")
    with pytest.raises(AccountUnchanged):
        disable_customer(customer, by=staff, reason="Second")
    assert AccountStatusChange.objects.count() == 1


def test_a_stale_copy_still_counts_once(customer, staff):
    stale = User.objects.get(pk=customer.pk)
    disable_customer(customer, by=staff, reason="First click")
    with pytest.raises(AccountUnchanged):
        disable_customer(stale, by=staff, reason="Second click")
    assert AccountStatusChange.objects.count() == 1


@pytest.mark.parametrize("action", [disable_customer, enable_customer])
@pytest.mark.parametrize("target", ["self", "staff", "superuser", "inactive staff"])
def test_protected_accounts_are_refused_by_the_service(staff, action, target):
    account = {
        "self": lambda: staff,
        "staff": StaffFactory,
        "superuser": SuperuserFactory,
        "inactive staff": lambda: StaffFactory(is_active=False),
    }[target]()
    before = account.is_active
    with pytest.raises(ProtectedAccount):
        action(account, by=staff, reason="Locking them out")
    assert User.objects.get(pk=account.pk).is_active is before
    assert not AccountStatusChange.objects.exists()


def test_a_customer_promoted_to_staff_since_it_was_loaded_is_refused(customer, staff):
    User.objects.filter(pk=customer.pk).update(is_staff=True)  # customer is now out of date
    with pytest.raises(ProtectedAccount):
        disable_customer(customer, by=staff, reason="Locking them out")
    assert User.objects.get(pk=customer.pk).is_active is True
    assert not AccountStatusChange.objects.exists()


@pytest.mark.parametrize("by", ["customer", "inactive staff"])
def test_only_active_staff_can_disable(customer, by):
    actor = UserFactory() if by == "customer" else StaffFactory(is_active=False)
    with pytest.raises(AccountChangeRefused):
        disable_customer(customer, by=actor, reason="No")
    assert User.objects.get(pk=customer.pk).is_active is True
    assert not AccountStatusChange.objects.exists()


def test_the_superuser_can_disable_a_customer(customer):
    disable_customer(customer, by=SuperuserFactory(), reason="Abuse")
    assert User.objects.get(pk=customer.pk).is_active is False


def test_enabling_leaves_cancelled_orders_cancelled(customer, staff):
    product = ProductFactory(stock=4)
    order = OrderFactory(user=customer)
    OrderLineFactory(order=order, product=product, quantity=1)
    disable_customer(customer, by=staff, reason="Fraud", cancel_open_orders=True)
    enable_customer(customer, by=staff, reason="Cleared")
    order.refresh_from_db()
    product.refresh_from_db()
    assert order.status == OrderStatus.CANCELLED
    assert product.stock == 5


def test_cancelled_orders_are_returned_oldest_first_and_other_customers_untouched(staff):
    customer, other = UserFactory(), UserFactory()
    first = OrderFactory(user=customer, status=OrderStatus.PREPARING)
    second = OrderFactory(user=customer, status=OrderStatus.PLACED)
    theirs = OrderFactory(user=other)
    done = OrderFactory(user=customer, status=OrderStatus.CANCELLED)

    result = disable_customer(customer, by=staff, reason="Fraud", cancel_open_orders=True)

    assert result.cancelled_orders == [first, second]
    assert Order.objects.get(pk=theirs.pk).status == OrderStatus.PLACED
    assert not OrderStatusChange.objects.filter(order=done).exists()


# --- All or nothing ---------------------------------------------------------------


def test_a_failed_audit_insert_leaves_the_account_active(customer, staff):
    key = make_session(customer)
    with (
        mock.patch.object(
            AccountStatusChange.objects, "create", side_effect=IntegrityError("disk full")
        ),
        pytest.raises(IntegrityError),
    ):
        disable_customer(customer, by=staff, reason="Abuse")
    assert User.objects.get(pk=customer.pk).is_active is True
    assert not AccountStatusChange.objects.exists()
    assert session_exists(key)


def test_a_failed_enable_audit_insert_leaves_the_account_disabled(customer, staff):
    disable_customer(customer, by=staff, reason="Abuse")
    with (
        mock.patch.object(
            AccountStatusChange.objects, "create", side_effect=IntegrityError("disk full")
        ),
        pytest.raises(IntegrityError),
    ):
        enable_customer(customer, by=staff, reason="Cleared")
    assert User.objects.get(pk=customer.pk).is_active is False
    assert AccountStatusChange.objects.count() == 1


def test_a_failed_cancel_rolls_back_the_whole_disable(customer, staff):
    product = ProductFactory(stock=10)
    first = OrderFactory(user=customer)
    OrderLineFactory(order=first, product=product, quantity=2)
    second = OrderFactory(user=customer, status=OrderStatus.PREPARING)
    OrderLineFactory(order=second, product=product, quantity=3)
    key = make_session(customer)
    real_change_status = order_services.change_status
    calls = []

    def fail_on_second(order, *args, **kwargs):
        calls.append(order)
        if len(calls) == 2:
            raise order_services.TransitionRefused("Something went wrong")
        return real_change_status(order, *args, **kwargs)

    with (
        mock.patch("accounts.services.change_status", side_effect=fail_on_second),
        pytest.raises(order_services.TransitionRefused),
    ):
        disable_customer(customer, by=staff, reason="Fraud", cancel_open_orders=True)

    assert len(calls) == 2  # the first cancel really ran before the failure
    product.refresh_from_db()
    assert User.objects.get(pk=customer.pk).is_active is True
    assert not AccountStatusChange.objects.exists()
    assert [o.status for o in Order.objects.order_by("pk")] == [
        OrderStatus.PLACED,
        OrderStatus.PREPARING,
    ]
    assert product.stock == 10
    assert not OrderStatusChange.objects.exists()
    assert not StockMovement.objects.exists()
    assert session_exists(key)


def test_a_failed_session_deletion_rolls_back_the_disable(customer, staff):
    with (
        mock.patch("accounts.services.end_sessions", side_effect=RuntimeError("boom")),
        pytest.raises(RuntimeError),
    ):
        disable_customer(customer, by=staff, reason="Abuse")
    assert User.objects.get(pk=customer.pk).is_active is True
    assert not AccountStatusChange.objects.exists()


def test_an_outer_rollback_undoes_the_disable(customer, staff):
    class Later(Exception):
        pass

    with pytest.raises(Later), transaction.atomic():
        disable_customer(customer, by=staff, reason="Abuse")
        raise Later
    assert User.objects.get(pk=customer.pk).is_active is True
    assert not AccountStatusChange.objects.exists()


# --- The account history is append-only -------------------------------------------


@pytest.fixture
def change(customer, staff):
    return disable_customer(customer, by=staff, reason="Abuse").change


def test_history_rows_cannot_be_edited(change):
    change.reason = "Edited"
    with pytest.raises(ImmutableHistoryError):
        change.save()
    with pytest.raises(ImmutableHistoryError):
        AccountStatusChange.objects.update(reason="Edited")
    with pytest.raises(ImmutableHistoryError):
        AccountStatusChange.objects.bulk_update([change], ["reason"])
    assert AccountStatusChange.objects.get().reason == "Abuse"


def test_history_rows_cannot_be_deleted(change):
    with pytest.raises(ImmutableHistoryError):
        change.delete()
    with pytest.raises(ImmutableHistoryError):
        AccountStatusChange.objects.all().delete()
    assert AccountStatusChange.objects.count() == 1


def test_deleting_either_account_cannot_erase_the_history(change, customer, staff):
    for account in (customer, staff):
        with pytest.raises(ProtectedError):
            account.delete()
    assert AccountStatusChange.objects.count() == 1


def test_the_database_refuses_a_blank_reason(customer, staff):
    with pytest.raises(IntegrityError), transaction.atomic():
        AccountStatusChange.objects.create(
            user=customer, action=AccountAction.DISABLED, reason="", changed_by=staff
        )


def test_the_database_refuses_a_change_to_your_own_account(staff):
    with pytest.raises(IntegrityError), transaction.atomic():
        AccountStatusChange.objects.create(
            user=staff, action=AccountAction.DISABLED, reason="Me", changed_by=staff
        )


def test_history_is_newest_first(customer, staff):
    disable_customer(customer, by=staff, reason="One")
    enable_customer(customer, by=staff, reason="Two")
    disable_customer(customer, by=staff, reason="Three")
    assert [c.reason for c in customer.account_status_changes.all()] == ["Three", "Two", "One"]


# --- Ending sessions --------------------------------------------------------------


def test_disabling_deletes_only_that_customers_sessions(customer, staff):
    mine = [make_session(customer), make_session(customer)]
    other = make_session(UserFactory())
    staff_session = make_session(staff)

    result = disable_customer(customer, by=staff, reason="Abuse")

    assert result.sessions_ended == 2
    assert not any(session_exists(key) for key in mine)
    assert session_exists(other) and session_exists(staff_session)


def test_enabling_touches_no_sessions(customer, staff):
    disable_customer(customer, by=staff, reason="Abuse")
    key = make_session(customer)
    enable_customer(customer, by=staff, reason="Cleared")
    assert session_exists(key)


CACHED_DB = "django.contrib.sessions.backends.cached_db"


def test_cached_db_sessions_are_removed_from_the_cache_too(customer, staff, settings):
    settings.SESSION_ENGINE = CACHED_DB
    settings.CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}
    cache.clear()
    key = make_session(customer, CACHED_DB)
    store_class = import_module(CACHED_DB).SessionStore
    assert store_class(key).load()  # cached
    other = make_session(UserFactory(), CACHED_DB)

    assert end_sessions(customer) == 1

    assert cache.get(store_class.cache_key_prefix + key) is None
    assert not store_class.get_model_class().objects.filter(session_key=key).exists()
    assert store_class(key).load() == {}
    assert store_class(other).load()[SESSION_KEY]


def test_expired_sessions_are_not_counted(customer):
    store = import_module(settings.SESSION_ENGINE).SessionStore()
    store[SESSION_KEY] = str(customer.pk)
    store.set_expiry(-60)
    store.create()
    assert end_sessions(customer) == 0


@pytest.mark.parametrize(
    "engine",
    [
        "django.contrib.sessions.backends.signed_cookies",
        "django.contrib.sessions.backends.cache",
        "django.contrib.sessions.backends.file",
    ],
)
def test_other_session_engines_are_refused(customer, settings, engine):
    settings.SESSION_ENGINE = engine
    [error] = check_session_engine()
    assert error.id == "accounts.E001"
    with pytest.raises(RuntimeError):
        end_sessions(customer)
    with pytest.raises(SystemCheckError):
        call_command("check")


@pytest.mark.parametrize("engine", ["django.contrib.sessions.backends.db", CACHED_DB])
def test_database_session_engines_pass_the_check(settings, engine):
    settings.SESSION_ENGINE = engine
    assert check_session_engine() == []


def test_the_project_uses_database_sessions():
    assert check_session_engine() == []
