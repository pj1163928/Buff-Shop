"""``change_status()`` beyond the three TDD rules: stale orders, who may act, reasons,
cancellation details, and the history and database safeguards."""

import uuid

import pytest
from django.db import IntegrityError, transaction

from accounts.tests.factories import StaffFactory, UserFactory
from cart.tests.factories import CartFactory, CartLineFactory
from catalog.models import Product
from catalog.tests.factories import ProductFactory
from orders.models import CancellationSource, Order, OrderStatus, OrderStatusChange
from orders.services import (
    CUSTOMER_CANCEL_REASON,
    StaleStatus,
    TransitionRefused,
    change_status,
    place_order,
)
from orders.tests.factories import OrderFactory, OrderLineFactory
from orders.transitions import TRANSITIONS, Actor
from stock.models import ImmutableHistoryError, MovementKind, StockMovement

pytestmark = pytest.mark.django_db


def placed_order(customer, *items):
    """A real order through checkout, so its stock was really deducted."""
    cart = CartFactory(user=customer)
    for product, quantity in items:
        CartLineFactory(cart=cart, product=product, quantity=quantity)
    return place_order(customer, submission_token=uuid.uuid4()).order


def cancel_as_customer(order):
    return change_status(order, OrderStatus.CANCELLED, actor=Actor.CUSTOMER, user=order.user)


# --- Stale orders: the conditional UPDATE ------------------------------------------------


def test_a_repeated_cancel_from_a_stale_copy_is_refused_and_restores_stock_once():
    customer = UserFactory()
    kit = ProductFactory(stock=4)
    order = placed_order(customer, (kit, 3))
    stale_copy = Order.objects.get(pk=order.pk)  # loaded while still Placed

    cancel_as_customer(order)
    with pytest.raises(StaleStatus) as refused:
        cancel_as_customer(stale_copy)

    assert refused.value.current == OrderStatus.CANCELLED
    kit.refresh_from_db()
    assert kit.stock == 4  # restored once, not twice
    assert StockMovement.objects.filter(kind=MovementKind.CANCEL).count() == 1
    assert OrderStatusChange.objects.filter(order=order).count() == 1


def test_a_customer_cancel_after_staff_started_preparing_is_refused():
    customer = UserFactory()
    order = OrderFactory(user=customer)
    customers_copy = Order.objects.get(pk=order.pk)
    change_status(order, OrderStatus.PREPARING, actor=Actor.STAFF, user=StaffFactory())

    with pytest.raises(StaleStatus) as refused:
        cancel_as_customer(customers_copy)

    assert refused.value.current == OrderStatus.PREPARING
    order.refresh_from_db()
    assert order.status == OrderStatus.PREPARING
    assert OrderStatusChange.objects.filter(order=order).count() == 1  # only staff's move


def test_a_refused_move_changes_nothing():
    order = OrderFactory(status=OrderStatus.PREPARING)
    with pytest.raises(TransitionRefused):
        cancel_as_customer(order)
    order.refresh_from_db()
    assert order.status == OrderStatus.PREPARING
    assert order.cancellation_source == ""
    assert not OrderStatusChange.objects.exists()


# --- Who may act -------------------------------------------------------------------------


def test_a_customer_cant_cancel_someone_elses_order():
    order = OrderFactory()
    with pytest.raises(TransitionRefused):
        change_status(order, OrderStatus.CANCELLED, actor=Actor.CUSTOMER, user=UserFactory())
    order.refresh_from_db()
    assert order.status == OrderStatus.PLACED


@pytest.mark.parametrize("make_user", [UserFactory, lambda: StaffFactory(is_active=False)])
def test_only_active_staff_can_act_as_staff(make_user):
    order = OrderFactory()
    with pytest.raises(TransitionRefused):
        change_status(order, OrderStatus.PREPARING, actor=Actor.STAFF, user=make_user())
    order.refresh_from_db()
    assert order.status == OrderStatus.PLACED


def test_no_move_leaves_cancelled_and_only_the_override_leaves_picked_up():
    assert not [move for move in TRANSITIONS if move[0] == OrderStatus.CANCELLED]
    leaving_picked_up = {
        actor
        for (old, _new), actors in TRANSITIONS.items()
        if old == OrderStatus.PICKED_UP
        for actor in actors
    }
    assert leaving_picked_up == {Actor.OVERRIDE}


# --- Reasons and cancellation details ---------------------------------------------------------


def test_customer_cancel_marks_the_order_cancelled_by_customer():
    order = OrderFactory()
    change = change_status(
        order,
        OrderStatus.CANCELLED,
        actor=Actor.CUSTOMER,
        user=order.user,
        reason="anything typed here is ignored",
    )
    order.refresh_from_db()
    assert order.cancellation_source == CancellationSource.CUSTOMER
    assert order.cancellation_reason == ""
    assert order.cancellation_display == "Cancelled by customer"
    assert change.reason == CUSTOMER_CANCEL_REASON


def test_staff_cancel_marks_the_order_cancelled_by_store_with_its_reason():
    order = OrderFactory(status=OrderStatus.READY)
    change_status(
        order,
        OrderStatus.CANCELLED,
        actor=Actor.STAFF,
        user=StaffFactory(),
        reason="  Item damaged in storage  ",
    )
    order.refresh_from_db()
    assert order.cancellation_source == CancellationSource.STORE
    assert order.cancellation_display == "Cancelled by store: Item damaged in storage"
    assert order.status_changes.get().reason == "Item damaged in storage"


def test_a_reason_over_200_characters_is_refused():
    order = OrderFactory()
    with pytest.raises(ValueError):
        change_status(
            order, OrderStatus.PREPARING, actor=Actor.STAFF, user=StaffFactory(), reason="x" * 201
        )
    order.refresh_from_db()
    assert order.status == OrderStatus.PLACED


def test_the_in_memory_order_is_updated():
    order = OrderFactory()
    cancel_as_customer(order)
    assert order.status == OrderStatus.CANCELLED
    assert order.cancellation_display == "Cancelled by customer"


def test_cancel_restores_every_line_including_discontinued_products():
    customer = UserFactory()
    hoodie = ProductFactory(stock=5)
    goggles = ProductFactory(stock=3)
    order = placed_order(customer, (hoodie, 2), (goggles, 3))
    Product.objects.filter(pk=goggles.pk).update(is_active=False)  # discontinued since

    cancel_as_customer(order)

    assert dict(Product.objects.values_list("pk", "stock")) == {hoodie.pk: 5, goggles.pk: 3}
    restores = StockMovement.objects.filter(order=order, kind=MovementKind.CANCEL)
    assert sorted(m.change for m in restores) == [2, 3]


# --- History and database safeguards -----------------------------------------------------------


def test_status_history_is_append_only():
    order = OrderFactory()
    change = cancel_as_customer(order)
    with pytest.raises(ImmutableHistoryError):
        change.save()
    with pytest.raises(ImmutableHistoryError):
        change.delete()
    with pytest.raises(ImmutableHistoryError):
        OrderStatusChange.objects.update(reason="rewritten")
    with pytest.raises(ImmutableHistoryError):
        OrderStatusChange.objects.bulk_update([change], ["reason"])
    with pytest.raises(ImmutableHistoryError):
        OrderStatusChange.objects.all().delete()


def test_database_refuses_a_history_row_that_changes_nothing():
    order = OrderFactory()
    with pytest.raises(IntegrityError), transaction.atomic():
        OrderStatusChange.objects.create(
            order=order, old_status="placed", new_status="placed", changed_by=order.user
        )


def test_database_requires_a_cancelled_order_to_say_who_cancelled_it():
    order = OrderFactory()
    with pytest.raises(IntegrityError), transaction.atomic():
        Order.objects.filter(pk=order.pk).update(status=OrderStatus.CANCELLED)


def test_database_refuses_cancellation_details_on_an_open_order():
    order = OrderFactory()
    with pytest.raises(IntegrityError), transaction.atomic():
        Order.objects.filter(pk=order.pk).update(cancellation_source=CancellationSource.STORE)


def test_a_failed_stock_restore_rolls_back_the_whole_cancel(monkeypatch):
    customer = UserFactory()
    order = OrderFactory(user=customer)
    OrderLineFactory(order=order, quantity=1)

    def broken_restore(*args, **kwargs):
        raise RuntimeError("disk full")

    monkeypatch.setattr("orders.services.change_stock", broken_restore)
    with pytest.raises(RuntimeError):
        cancel_as_customer(order)

    order.refresh_from_db()
    assert order.status == OrderStatus.PLACED
    assert not OrderStatusChange.objects.exists()


@pytest.mark.parametrize("reason", ["", "   "])
def test_a_staff_cancel_without_a_reason_is_refused(reason):
    """The backstop to the dashboard form: the customer is always told why."""
    product = ProductFactory(stock=5)
    order = OrderFactory(status=OrderStatus.PREPARING)
    OrderLineFactory(order=order, product=product, quantity=2)
    with pytest.raises(ValueError, match="needs a reason"):
        change_status(
            order, OrderStatus.CANCELLED, actor=Actor.STAFF, user=StaffFactory(), reason=reason
        )
    order.refresh_from_db()
    product.refresh_from_db()
    assert order.status == OrderStatus.PREPARING
    assert product.stock == 5
    assert not OrderStatusChange.objects.exists()
    assert not StockMovement.objects.exists()


def test_a_store_cancel_label_never_comes_out_blank():
    # change_status() always stores a reason now; the label still copes without one.
    order = OrderFactory(status=OrderStatus.CANCELLED, cancellation_source=CancellationSource.STORE)
    assert order.cancellation_display == "Cancelled by store"
    assert OrderFactory().cancellation_display == ""


def test_a_history_row_reads_as_its_order_and_move_never_the_code():
    order = OrderFactory()
    change = cancel_as_customer(order)
    assert str(change) == f"{order.order_number}: Placed → Cancelled"
    assert order.pickup_code not in str(change)
