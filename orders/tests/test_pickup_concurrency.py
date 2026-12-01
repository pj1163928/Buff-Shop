"""Pickup verification on real SQLite, from separate threads and connections (Phase 10).

Like ``test_concurrency.py``: each thread has its own database connection and
a barrier releases them all at once, so this checks what the database
actually does when staff act at the same moment.
"""

import threading

import pytest
from django.db import connection

from accounts.tests.factories import StaffFactory
from catalog.models import Product
from catalog.tests.factories import ProductFactory
from orders.models import Order, OrderStatus, OrderStatusChange, PickupFailure
from orders.services import HandoverRefused, check_pickup_code, confirm_handover
from orders.tests.factories import OrderFactory, OrderLineFactory
from stock.models import StockMovement

# Real commits are needed so each thread's connection sees the others' writes.
pytestmark = pytest.mark.django_db(transaction=True)

CODE = "K7F29Q"


def race(calls) -> list[str]:
    """Run each zero-argument callable in its own thread, all at once. Returns their outcomes."""
    barrier = threading.Barrier(len(calls))
    outcomes: list[str] = []
    lock = threading.Lock()

    def worker(call) -> None:
        try:
            barrier.wait(timeout=10)
            outcome = call()
        except Exception as error:  # noqa: BLE001 - reported to the test, not hidden
            outcome = f"error: {error!r}"
        finally:
            connection.close()
        with lock:
            outcomes.append(outcome)

    threads = [threading.Thread(target=worker, args=(call,)) for call in calls]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=60)
    return sorted(outcomes)


def confirm(staff):
    def call() -> str:
        try:
            confirm_handover(CODE, user=staff)
        except HandoverRefused as refused:
            return str(refused.check.outcome)
        return "handed over"

    return call


def check(staff, typed):
    return lambda: str(check_pickup_code(typed, user=staff).outcome)


def test_two_staff_confirming_at_once_record_one_pickup_and_touch_no_stock():
    product = ProductFactory(stock=5)
    order = OrderFactory(status=OrderStatus.READY, pickup_code=CODE)
    OrderLineFactory(order=order, product=product, quantity=2)
    first, second = StaffFactory(), StaffFactory()

    outcomes = race([confirm(first), confirm(second), confirm(first)])

    assert outcomes == ["already_used", "already_used", "handed over"]
    assert Order.objects.get(pk=order.pk).status == OrderStatus.PICKED_UP
    assert OrderStatusChange.objects.filter(order=order).count() == 1
    assert Product.objects.get(pk=product.pk).stock == 5
    assert not StockMovement.objects.filter(order=order).exists()


def test_simultaneous_wrong_codes_cannot_get_past_the_limit(monkeypatch):
    """The failure count and the new failure are one serialised step, so a burst
    of simultaneous guesses gets no more tries than the limit allows."""
    monkeypatch.setattr("orders.services.PICKUP_FAILURE_LIMIT", 3)
    staff = StaffFactory()
    for typed in ("ABC-222", "ABC-223"):  # 2 of the 3 allowed failures used already
        check_pickup_code(typed, user=staff)

    outcomes = race([check(staff, f"ABC-23{d}") for d in "23456789"])  # all well-formed

    # Exactly one more code was looked up; the other 7 were paused.
    assert outcomes == ["not_found"] + ["rate_limited"] * 7
    assert PickupFailure.objects.filter(user=staff).count() == 3
