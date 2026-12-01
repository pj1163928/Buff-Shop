"""Typed pickup codes: normalising, validating, and the database rules that make
one code mean exactly one order (Phase 10)."""

import importlib

import pytest
from django.db import IntegrityError, transaction

from orders.codes import (
    MAX_TYPED_PICKUP_CODE_LENGTH,
    PICKUP_CODE_ALPHABET,
    is_valid_pickup_code,
    new_pickup_code,
    normalize_pickup_code,
)
from orders.tests.factories import OrderFactory


@pytest.mark.parametrize(
    "typed",
    ["K7F-29Q", "k7f29q", " k7f-29q ", "K7F 29Q", "\tk7f-29q\n", "k-7-f-2-9-q"],
)
def test_typed_codes_normalise_to_the_stored_form(typed):
    assert normalize_pickup_code(typed) == "K7F29Q"


@pytest.mark.parametrize(
    "code",
    ["", "K7F29", "K7F29QQ", "K7F29O", "K7F290", "K7F291", "K7F29I", "K7F2#Q", "K7F29q"],
)
def test_invalid_codes_are_recognised(code):
    assert not is_valid_pickup_code(code)


def test_generated_codes_are_valid_and_the_alphabet_has_no_look_alikes():
    assert not set("0O1I") & set(PICKUP_CODE_ALPHABET)
    assert all(is_valid_pickup_code(new_pickup_code()) for _ in range(200))
    assert is_valid_pickup_code(normalize_pickup_code("ABC-234"))  # the example staff see


def test_max_typed_length_leaves_room_for_a_hyphen_and_spaces_only():
    assert 7 < MAX_TYPED_PICKUP_CODE_LENGTH <= 32


# --- Database rules -------------------------------------------------------------


@pytest.mark.django_db
@pytest.mark.parametrize(
    "bad",
    ["k7f29q", "K7F-29", "K7F29", "K7F 29", "K7F29O", "K7F290", "K7F291", "K7F29I"],
    ids=["lower", "hyphen", "short", "space", "O", "zero", "one", "I"],
)
def test_database_refuses_a_code_that_is_not_normalised(bad):
    with pytest.raises(IntegrityError), transaction.atomic():
        OrderFactory(pickup_code=bad)


@pytest.mark.django_db
def test_database_refuses_a_duplicate_code():
    OrderFactory(pickup_code="K7F29Q")
    with pytest.raises(IntegrityError), transaction.atomic():
        OrderFactory(pickup_code="K7F29Q")


# --- The migration's pre-check -------------------------------------------------------

migration = importlib.import_module("orders.migrations.0003_pickup_verification")


def test_pre_check_passes_valid_unique_codes():
    rows = [("BUF-2026-00001", "K7F29Q"), ("BUF-2026-00002", "ABC234")]
    assert migration.find_incompatible_codes(rows) == ([], [])


def test_pre_check_reports_order_numbers_never_codes():
    rows = [
        ("BUF-2026-00001", "K7F29Q"),
        ("BUF-2026-00002", "k7f29q"),  # same code once case is ignored
        ("BUF-2026-00003", "AB-234"),  # wrong format
        ("BUF-2026-00004", "ABC234"),
    ]
    malformed, duplicates = migration.find_incompatible_codes(rows)
    assert malformed == ["BUF-2026-00002", "BUF-2026-00003"]
    assert duplicates == ["BUF-2026-00001", "BUF-2026-00002"]


def test_pre_check_stops_the_migration_without_changing_anything(monkeypatch):
    class FakeOrders:
        @staticmethod
        def values_list(*fields):
            class Rows(list):
                def iterator(self):
                    return iter(self)

            return Rows([("BUF-2026-00007", "k7f-29q"), ("BUF-2026-00008", "K7F29Q")])

    class FakeOrder:
        objects = FakeOrders

    class FakeApps:
        @staticmethod
        def get_model(app, name):
            return FakeOrder

    with pytest.raises(RuntimeError) as refused:
        migration.check_existing_pickup_codes(FakeApps, None)
    text = str(refused.value)
    assert "BUF-2026-00007" in text and "BUF-2026-00008" in text
    assert "K7F" not in text.upper().replace("BUF", "")  # no code, in any form
    assert "never regenerated" in text
