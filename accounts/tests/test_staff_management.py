"""``create_staff()`` and ``remove_staff()``: the superuser managing staff (Phase 17)."""

import logging

import pytest
from django.core.exceptions import ValidationError
from django.db import transaction

from accounts.models import User
from accounts.services import (
    AccountChangeRefused,
    EmailInUse,
    NotStaff,
    ProtectedAccount,
    StaffAction,
    create_staff,
    remove_staff,
)
from accounts.tests.factories import StaffFactory, SuperuserFactory, UserFactory
from catalog.tests.factories import ProductFactory
from orders.models import Order, OrderStatus, OrderStatusChange
from orders.services import change_status
from orders.tests.factories import OrderFactory
from orders.transitions import Actor
from stock.models import MovementKind, StockMovement
from stock.services import change_stock

pytestmark = pytest.mark.django_db

PASSWORD = "Stampede-Counter-26"


def new_staff(by, **overrides):
    fields = {
        "email": "Casey.New@BuffShop.test ",
        "first_name": "Casey",
        "last_name": "New",
        "password": PASSWORD,
    } | overrides
    return create_staff(by=by, **fields)


def staff_log_lines(caplog):
    return [r for r in caplog.records if r.name == "accounts.staff"]


# --- create_staff() ----------------------------------------------------------------


def test_create_staff_makes_an_active_staff_account_never_a_superuser(
    django_capture_on_commit_callbacks,
):
    owner = SuperuserFactory()
    with django_capture_on_commit_callbacks(execute=True):
        account = new_staff(owner)
    account = User.objects.get(pk=account.pk)
    assert account.email == "casey.new@buffshop.test"
    assert (account.first_name, account.last_name) == ("Casey", "New")
    assert (account.is_active, account.is_staff, account.is_superuser) == (True, True, False)
    assert account.check_password(PASSWORD)


@pytest.mark.parametrize(
    "by",
    [
        pytest.param(lambda: StaffFactory(), id="plain-staff"),
        pytest.param(lambda: UserFactory(), id="customer"),
        pytest.param(lambda: SuperuserFactory(is_active=False), id="inactive-superuser"),
    ],
)
def test_only_an_active_superuser_can_add_staff(by):
    actor = by()
    before = User.objects.count()
    with pytest.raises(AccountChangeRefused):
        new_staff(actor)
    assert User.objects.count() == before
    assert not User.objects.filter(email="casey.new@buffshop.test").exists()


@pytest.mark.parametrize("email", ["pat@buffs.test", "  PAT@Buffs.TEST "])
def test_an_existing_customer_is_never_overwritten(email):
    customer = UserFactory(email="pat@buffs.test", first_name="Pat", last_name="Lee")
    with pytest.raises(EmailInUse):
        new_staff(SuperuserFactory(), email=email, first_name="Someone", last_name="Else")
    customer.refresh_from_db()
    assert (customer.first_name, customer.last_name) == ("Pat", "Lee")
    assert (customer.is_staff, customer.is_superuser) == (False, False)
    assert customer.check_password("Buffalo-Stampede-26")
    assert User.objects.filter(email="pat@buffs.test").count() == 1


@pytest.mark.parametrize(
    "overrides",
    [{"email": "  "}, {"first_name": " "}, {"last_name": ""}],
)
def test_blank_details_are_refused(overrides):
    with pytest.raises(ValueError):
        new_staff(SuperuserFactory(), **overrides)
    assert not User.objects.filter(is_staff=True, is_superuser=False).exists()


@pytest.mark.parametrize("password", ["short1", "password123", "12345678901", "Casey.New"])
def test_the_password_validators_apply(password):
    with pytest.raises(ValidationError):
        new_staff(SuperuserFactory(), password=password)
    assert not User.objects.filter(email="casey.new@buffshop.test").exists()


def test_creating_staff_logs_ids_action_and_time_once_saved(
    caplog, django_capture_on_commit_callbacks
):
    owner = SuperuserFactory()
    with (
        caplog.at_level(logging.INFO, logger="accounts.staff"),
        django_capture_on_commit_callbacks(execute=True),
    ):
        account = new_staff(owner)
        assert staff_log_lines(caplog) == []  # not before the commit
    [line] = staff_log_lines(caplog)
    assert line.levelno == logging.INFO
    assert (line.event, line.action, line.actor_id, line.target_id) == (
        "staff_management",
        StaffAction.CREATED,
        owner.pk,
        account.pk,
    )
    assert line.at
    message = line.getMessage()
    assert f"action=staff_created actor_id={owner.pk} target_id={account.pk} at=" in message
    # Ids only: never an email, a name or the password.
    for private in ("casey", "Casey", "New", PASSWORD, owner.email):
        assert private not in message


def test_nothing_is_logged_when_creating_rolls_back(caplog):
    with (
        caplog.at_level(logging.INFO, logger="accounts.staff"),
        pytest.raises(RuntimeError),
        transaction.atomic(),
    ):
        new_staff(SuperuserFactory())
        raise RuntimeError("outer failure")
    assert staff_log_lines(caplog) == []
    assert not User.objects.filter(email="casey.new@buffshop.test").exists()


# --- remove_staff() -----------------------------------------------------------------


def test_removing_staff_keeps_the_account_orders_and_history():
    owner = SuperuserFactory()
    member = StaffFactory()
    product = ProductFactory(stock=0)
    change_stock(product, 4, kind=MovementKind.RECEIVE, user=member)
    order = OrderFactory()
    change_status(order, OrderStatus.PREPARING, actor=Actor.STAFF, user=member)
    own_order = OrderFactory(user=member)

    remove_staff(member, by=owner)

    member = User.objects.get(pk=member.pk)
    assert (member.is_active, member.is_staff, member.is_superuser) == (True, False, False)
    assert member.check_password("Buffalo-Stampede-26")
    assert User.objects.customers().filter(pk=member.pk).exists()
    assert list(Order.objects.filter(user=member)) == [own_order]
    assert OrderStatusChange.objects.filter(changed_by=member).count() == 1
    assert StockMovement.objects.filter(user=member).count() == 1


def test_the_superuser_cannot_remove_their_own_rights():
    owner = SuperuserFactory()
    with pytest.raises(ProtectedAccount):
        remove_staff(owner, by=owner)
    owner.refresh_from_db()
    assert (owner.is_staff, owner.is_superuser) == (True, True)


def test_another_superusers_rights_cannot_be_removed():
    owner, other = SuperuserFactory(), SuperuserFactory()
    with pytest.raises(ProtectedAccount):
        remove_staff(other, by=owner)
    other.refresh_from_db()
    assert (other.is_staff, other.is_superuser) == (True, True)


def test_an_out_of_date_copy_cannot_reach_a_superuser():
    owner = SuperuserFactory()
    member = StaffFactory()
    stale_copy = User.objects.get(pk=member.pk)
    User.objects.filter(pk=member.pk).update(is_superuser=True)
    with pytest.raises(ProtectedAccount):
        remove_staff(stale_copy, by=owner)
    assert User.objects.get(pk=member.pk).is_staff is True


@pytest.mark.parametrize(
    "by",
    [
        pytest.param(lambda: StaffFactory(), id="plain-staff"),
        pytest.param(lambda: UserFactory(), id="customer"),
        pytest.param(lambda: SuperuserFactory(is_active=False), id="inactive-superuser"),
    ],
)
def test_only_an_active_superuser_can_remove_staff(by):
    member = StaffFactory()
    with pytest.raises(AccountChangeRefused):
        remove_staff(member, by=by())
    assert User.objects.get(pk=member.pk).is_staff is True


def test_removing_twice_or_from_a_customer_changes_nothing(caplog):
    owner = SuperuserFactory()
    member = StaffFactory()
    remove_staff(member, by=owner)
    with caplog.at_level(logging.INFO, logger="accounts.staff"):
        with pytest.raises(NotStaff):
            remove_staff(User.objects.get(pk=member.pk), by=owner)
        with pytest.raises(NotStaff):
            remove_staff(UserFactory(), by=owner)
    assert staff_log_lines(caplog) == []


def test_removing_staff_logs_ids_action_and_time_once_saved(
    caplog, django_capture_on_commit_callbacks
):
    owner = SuperuserFactory()
    member = StaffFactory()
    with (
        caplog.at_level(logging.INFO, logger="accounts.staff"),
        django_capture_on_commit_callbacks(execute=True),
    ):
        remove_staff(member, by=owner)
    [line] = staff_log_lines(caplog)
    assert (line.event, line.action, line.actor_id, line.target_id) == (
        "staff_management",
        StaffAction.REMOVED,
        owner.pk,
        member.pk,
    )
    assert member.email not in line.getMessage()
