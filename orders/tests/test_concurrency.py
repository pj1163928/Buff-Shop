"""Simultaneous checkouts on real SQLite, from separate threads and connections.

Like ``stock/tests/test_concurrency.py``: each thread has its own database
connection, and a barrier releases them all at once, so this checks what the
database actually does when checkouts race.
"""

import threading
import uuid

import pytest
from django.db import connection

from accounts.tests.factories import UserFactory
from cart.models import CartLine
from cart.tests.factories import CartFactory, CartLineFactory
from catalog.models import Product
from catalog.tests.factories import ProductFactory
from orders.models import Order
from orders.services import CheckoutRefused, place_order
from stock.models import StockMovement

# Real commits are needed so each thread's connection sees the others' writes.
pytestmark = pytest.mark.django_db(transaction=True)


def race(attempts: list[tuple]) -> list[str]:
    """Run ``place_order(user, submission_token=token)`` for each attempt, all at once.

    Returns each thread's outcome: "created", "repeat", "refused", or the error.
    """
    barrier = threading.Barrier(len(attempts))
    outcomes: list[str] = []
    lock = threading.Lock()

    def worker(user, token) -> None:
        try:
            barrier.wait(timeout=10)
            try:
                placed = place_order(user, submission_token=token)
                outcome = "created" if placed.created else "repeat"
            except CheckoutRefused:
                outcome = "refused"
        except Exception as error:  # noqa: BLE001 - reported to the test, not hidden
            outcome = f"error: {error!r}"
        finally:
            connection.close()
        with lock:
            outcomes.append(outcome)

    threads = [threading.Thread(target=worker, args=attempt) for attempt in attempts]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=60)
    return sorted(outcomes)


def test_two_simultaneous_checkouts_for_the_last_unit_only_one_succeeds():
    last_one = ProductFactory(stock=1)
    customers = [UserFactory(), UserFactory()]
    for customer in customers:
        CartLineFactory(cart=CartFactory(user=customer), product=last_one, quantity=1)

    outcomes = race([(customer, uuid.uuid4()) for customer in customers])

    assert outcomes == ["created", "refused"]
    assert Product.objects.get(pk=last_one.pk).stock == 0
    order = Order.objects.get()
    assert StockMovement.objects.get().order == order
    # The winner's cart is empty; the loser's is exactly as it was.
    loser = next(c for c in customers if c != order.user)
    assert not CartLine.objects.filter(cart__user=order.user).exists()
    assert CartLine.objects.get(cart__user=loser).quantity == 1


def test_simultaneous_repeats_of_one_submission_make_one_order():
    product = ProductFactory(stock=10)
    customer = UserFactory()
    CartLineFactory(cart=CartFactory(user=customer), product=product, quantity=2)
    token = uuid.uuid4()

    outcomes = race([(customer, token)] * 3)

    assert outcomes == ["created", "repeat", "repeat"]
    assert Order.objects.count() == 1
    assert Product.objects.get(pk=product.pk).stock == 8


def test_simultaneous_checkouts_get_different_order_numbers():
    customers = [UserFactory() for _ in range(4)]
    for customer in customers:
        CartLineFactory(cart=CartFactory(user=customer), quantity=1)

    outcomes = race([(customer, uuid.uuid4()) for customer in customers])

    assert outcomes == ["created"] * 4
    numbers = sorted(Order.objects.values_list("order_number", flat=True))
    assert [n[-5:] for n in numbers] == ["00001", "00002", "00003", "00004"]
