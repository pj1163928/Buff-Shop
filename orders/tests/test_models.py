"""Order models, pickup codes and the QR image."""

import io
import secrets

import pytest
from django.db import IntegrityError
from PIL import Image

from orders import codes
from orders.codes import PICKUP_CODE_ALPHABET, format_pickup_code, new_pickup_code
from orders.models import Order, OrderNumberSequence, OrderStatus, format_order_number
from orders.qr import qr_png
from orders.tests.factories import OrderFactory, OrderLineFactory

# --- Pickup codes -------------------------------------------------------------


def test_alphabet_has_no_look_alikes():
    assert len(PICKUP_CODE_ALPHABET) == 32
    assert len(set(PICKUP_CODE_ALPHABET)) == 32
    assert not set(PICKUP_CODE_ALPHABET) & set("0O1I")
    assert set(PICKUP_CODE_ALPHABET) <= set("ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789")


def test_new_codes_are_six_safe_characters_and_vary():
    drawn = {new_pickup_code() for _ in range(200)}
    assert all(len(code) == 6 and set(code) <= set(PICKUP_CODE_ALPHABET) for code in drawn)
    assert len(drawn) > 190  # random, not derived from anything


def test_codes_come_from_the_secrets_module(monkeypatch):
    picks = []
    monkeypatch.setattr(codes.secrets, "choice", lambda seq: picks.append(seq) or "Z")
    assert new_pickup_code() == "ZZZZZZ"
    assert picks == [PICKUP_CODE_ALPHABET] * 6
    assert codes.secrets is secrets


def test_codes_are_shown_in_two_groups_of_three():
    assert format_pickup_code("K7F29Q") == "K7F-29Q"


# --- Orders --------------------------------------------------------------------


def test_order_number_format():
    assert format_order_number(2026, 1042) == "BUF-2026-01042"
    assert format_order_number(2026, 1) == "BUF-2026-00001"


@pytest.mark.django_db
def test_sequence_counts_per_year():
    assert [OrderNumberSequence.next_number(2026) for _ in range(3)] == [1, 2, 3]
    assert OrderNumberSequence.next_number(2027) == 1
    assert OrderNumberSequence.next_number(2026) == 4


@pytest.mark.django_db
def test_order_shows_its_number_never_its_code():
    order = OrderFactory(order_number="BUF-2026-00007", pickup_code="K7F29Q")
    assert str(order) == "BUF-2026-00007"
    assert repr(order) == "<Order: BUF-2026-00007>"
    assert order.pickup_code_display == "K7F-29Q"


@pytest.mark.django_db
def test_order_line_quantity_must_be_at_least_one():
    with pytest.raises(IntegrityError):
        OrderLineFactory(quantity=0)


@pytest.mark.django_db
def test_order_line_str():
    line = OrderLineFactory(product_name="Kit", quantity=2)
    assert str(line) == "2 × Kit"


# --- QR ------------------------------------------------------------------------


def test_qr_png_is_a_square_image_big_enough_for_a_webcam():
    image = Image.open(io.BytesIO(qr_png("K7F-29Q")))
    assert image.format == "PNG"
    assert image.size == (290, 290)  # 21 modules + 2 × 4 border, at 10 px each


@pytest.mark.django_db
def test_open_orders_are_placed_preparing_and_ready():
    orders = {status: OrderFactory(status=status) for status in OrderStatus}
    assert set(Order.objects.open()) == {
        orders[OrderStatus.PLACED],
        orders[OrderStatus.PREPARING],
        orders[OrderStatus.READY],
    }
