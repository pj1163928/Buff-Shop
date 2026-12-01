"""create_product() and update_product(): atomic saves, opening stock, and photo files."""

import io
import logging
from decimal import Decimal

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import DatabaseError, transaction
from PIL import Image

from accounts.tests.factories import StaffFactory
from catalog.images import prepare_product_image
from catalog.models import Category, Product
from catalog.services import OPENING_STOCK_NOTE, create_product, update_product
from catalog.tests.factories import ProductFactory
from stock.models import MovementKind, StockMovement
from stock.services import MAX_STOCK_CHANGE, change_stock

pytestmark = pytest.mark.django_db


@pytest.fixture
def staff():
    return StaffFactory()


def photo(color=(69, 0, 18)):
    """The processed copy of a small upload, as the form hands it over."""
    buffer = io.BytesIO()
    Image.new("RGB", (40, 30), color).save(buffer, format="PNG")
    return prepare_product_image(SimpleUploadedFile("p.png", buffer.getvalue()))


def new_product(**fields) -> Product:
    return Product(
        title=fields.pop("title", "Buff Cap"),
        category=Category.objects.get(name="Merchandise"),
        price=Decimal("15.00"),
        **fields,
    )


def stored_files(settings) -> set[str]:
    media = settings.MEDIA_ROOT
    if not media.exists():
        return set()
    return {str(p.relative_to(media)) for p in media.rglob("*") if p.is_file()}


# --- create_product -----------------------------------------------------------------


def test_zero_opening_stock_records_no_movement(staff):
    product = create_product(new_product(), opening_stock=0, user=staff)
    product.refresh_from_db()
    assert product.stock == 0
    assert not StockMovement.objects.filter(product=product).exists()


def test_positive_opening_stock_records_exactly_one_receive(staff):
    product = create_product(new_product(), opening_stock=12, user=staff)
    product.refresh_from_db()
    assert product.stock == 12
    movement = StockMovement.objects.get(product=product)
    assert (movement.change, movement.resulting_stock) == (12, 12)
    assert movement.kind == MovementKind.RECEIVE
    assert movement.user == staff
    assert movement.reason == OPENING_STOCK_NOTE == "Opening stock"
    assert movement.order is None


def test_failed_stock_movement_rolls_back_the_product_and_its_photo(staff, settings, monkeypatch):
    def refuse(*args, **kwargs):
        raise DatabaseError("the stock history couldn't be written")

    monkeypatch.setattr("catalog.services.change_stock", refuse)
    product = new_product(image=photo())

    with pytest.raises(DatabaseError):
        create_product(product, opening_stock=5, user=staff)

    assert not Product.objects.filter(title="Buff Cap").exists()
    assert not StockMovement.objects.exists()
    assert stored_files(settings) == set()
    assert product.pk is None  # it can be saved again, as new


@pytest.mark.parametrize("opening_stock", [-1, MAX_STOCK_CHANGE + 1])
def test_opening_stock_the_helper_refuses_creates_nothing(staff, settings, opening_stock):
    with pytest.raises(ValueError):
        create_product(new_product(image=photo()), opening_stock=opening_stock, user=staff)
    assert not Product.objects.exists()
    assert stored_files(settings) == set()


def test_stock_is_never_set_directly(staff):
    with pytest.raises(ValueError, match="starts at 0"):
        create_product(new_product(stock=7), opening_stock=0, user=staff)
    assert not Product.objects.exists()


def test_a_saved_product_is_refused(staff):
    product = ProductFactory()
    with pytest.raises(ValueError, match="new products"):
        create_product(product, opening_stock=0, user=staff)


def test_new_photo_is_stored_once_under_a_random_name(staff, settings):
    product = create_product(new_product(image=photo()), opening_stock=0, user=staff)
    assert stored_files(settings) == {product.image.name}
    assert product.image.name.startswith("products/")
    assert product.image.name.endswith(".png")


# --- update_product -----------------------------------------------------------------


def test_update_never_writes_stock(staff):
    product = ProductFactory(stock=20)
    stale = Product.objects.get(pk=product.pk)
    change_stock(product, -5, kind=MovementKind.ADJUST, user=staff, reason="Recount")

    stale.title = "Renamed"
    stale.stock = 999
    update_product(stale)

    product.refresh_from_db()
    assert product.title == "Renamed"
    assert product.stock == 15


def test_replaced_photo_is_deleted_after_commit(
    staff, settings, django_capture_on_commit_callbacks
):
    product = create_product(new_product(image=photo()), opening_stock=0, user=staff)
    old = product.image.name

    with django_capture_on_commit_callbacks() as callbacks:
        product.image = photo((0, 0, 255))
        update_product(product)
        # Not before the commit: the old photo is still on disk.
        assert old in stored_files(settings)
    for callback in callbacks:
        callback()

    assert stored_files(settings) == {product.image.name}
    assert product.image.name != old


def test_old_photo_is_kept_if_the_outer_transaction_rolls_back(staff, settings):
    product = create_product(new_product(image=photo()), opening_stock=0, user=staff)
    old = product.image.name

    with pytest.raises(RuntimeError), transaction.atomic():
        product.image = photo((0, 0, 255))
        update_product(product)
        raise RuntimeError("something later failed")

    assert old in stored_files(settings)
    product.refresh_from_db()
    assert product.image.name == old


def test_failed_save_deletes_the_new_photo_and_keeps_the_old(staff, settings, monkeypatch):
    product = create_product(new_product(image=photo()), opening_stock=0, user=staff)
    old = product.image.name

    def broken_save(self, *args, **kwargs):
        raise DatabaseError("disk I/O error")

    monkeypatch.setattr(Product, "save", broken_save)
    product.image = photo((0, 0, 255))
    with pytest.raises(DatabaseError):
        update_product(product)

    assert stored_files(settings) == {old}
    assert Product.objects.get(pk=product.pk).image.name == old


def test_removed_photo_is_deleted_after_commit(staff, settings, django_capture_on_commit_callbacks):
    product = create_product(new_product(image=photo()), opening_stock=0, user=staff)
    with django_capture_on_commit_callbacks(execute=True):
        product.image = ""
        update_product(product)
    assert stored_files(settings) == set()
    assert not Product.objects.get(pk=product.pk).image


def test_failed_delete_after_commit_is_logged_not_raised(
    staff, settings, monkeypatch, caplog, django_capture_on_commit_callbacks
):
    product = create_product(new_product(image=photo()), opening_stock=0, user=staff)
    old = product.image.name
    storage = Product._meta.get_field("image").storage

    def broken_delete(name):
        raise PermissionError("read-only file system")

    monkeypatch.setattr(storage, "delete", broken_delete)
    with (
        caplog.at_level(logging.WARNING, logger="catalog.services"),
        django_capture_on_commit_callbacks(execute=True),
    ):
        product.image = photo((0, 0, 255))
        update_product(product)

    assert Product.objects.get(pk=product.pk).image.name == product.image.name != old
    assert f"Couldn't delete the product image file {old}" in caplog.text


def test_a_photo_another_product_uses_is_not_deleted(
    staff, settings, django_capture_on_commit_callbacks
):
    product = create_product(new_product(image=photo()), opening_stock=0, user=staff)
    shared = product.image.name
    ProductFactory(image=shared)

    with django_capture_on_commit_callbacks(execute=True):
        product.image = photo((0, 0, 255))
        update_product(product)

    assert shared in stored_files(settings)


def test_saving_without_a_new_photo_keeps_the_file(
    staff, settings, django_capture_on_commit_callbacks
):
    product = create_product(new_product(image=photo()), opening_stock=0, user=staff)
    with django_capture_on_commit_callbacks(execute=True):
        product.price = Decimal("17.00")
        update_product(product)
    assert stored_files(settings) == {product.image.name}
