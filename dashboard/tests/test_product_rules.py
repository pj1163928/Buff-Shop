"""Phase 13's TDD rules for staff product add and edit."""

import html
import io
import random
import re
from decimal import Decimal

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from PIL import Image

from accounts.tests.factories import StaffFactory
from catalog.images import MAX_IMAGE_BYTES
from catalog.models import Category, Product
from catalog.tests.factories import ProductFactory
from dashboard.views import ProductUpdateView
from stock.models import MovementKind, StockMovement
from stock.services import change_stock

pytestmark = pytest.mark.django_db


@pytest.fixture
def staff_client(client):
    client.force_login(StaffFactory())
    return client


def image_upload(image_format: str, name: str, size=(40, 30)) -> SimpleUploadedFile:
    buffer = io.BytesIO()
    Image.new("RGB", size, (69, 0, 18)).save(buffer, format=image_format)
    return SimpleUploadedFile(name, buffer.getvalue())


def six_megabyte_png() -> SimpleUploadedFile:
    """A real PNG over 5 MB: random pixels don't compress."""
    noise = random.Random(13).randbytes(1500 * 1400 * 3)
    buffer = io.BytesIO()
    Image.frombytes("RGB", (1500, 1400), noise).save(buffer, format="PNG", compress_level=1)
    assert buffer.tell() > MAX_IMAGE_BYTES
    return SimpleUploadedFile("big.png", buffer.getvalue())


def add_product_data(**overrides) -> dict:
    return {
        "title": "Buff Cap",
        "category": Category.objects.get(name="Merchandise").pk,
        "description": "A maroon cap.",
        "price": "15.00",
        "alt_text": "",
        "low_stock_threshold": "5",
        "is_active": "on",
        "opening_stock": "0",
        **overrides,
    }


def stored_files(settings) -> list:
    media = settings.MEDIA_ROOT
    return [path for path in media.rglob("*") if path.is_file()] if media.exists() else []


@pytest.mark.parametrize(
    ("make_upload", "message"),
    [
        (
            lambda: SimpleUploadedFile("cap.jpg", b"just some text, not a picture"),
            "Upload a JPEG, PNG or WebP image. This file isn't one of those.",
        ),
        (
            lambda: image_upload("GIF", "cap.gif"),
            "Upload a JPEG, PNG or WebP image. This file isn't one of those.",
        ),
        (six_megabyte_png, "This image is larger than 5 MB. Please upload a smaller file."),
    ],
    ids=["text-renamed-jpg", "gif", "6mb-png"],
)
def test_image_upload_validation(staff_client, settings, make_upload, message):
    response = staff_client.post(
        reverse("dashboard:product_create"), add_product_data(image=make_upload())
    )

    assert response.status_code == 200
    page = response.content.decode()
    error = re.search(r'<div id="id_image_error">(.*?)</div>', page, re.S)
    assert error, "the error should be shown at the image field"
    assert message in html.unescape(error.group(1))
    assert not Product.objects.filter(title="Buff Cap").exists()
    assert stored_files(settings) == []


def test_image_upload_validation_accepts_small_png(staff_client, settings):
    response = staff_client.post(
        reverse("dashboard:product_create"), add_product_data(image=image_upload("PNG", "c.png"))
    )

    assert response.status_code == 302
    product = Product.objects.get(title="Buff Cap")
    assert product.image
    assert stored_files(settings) == [settings.MEDIA_ROOT / product.image.name]


def test_edit_form_cannot_change_stock(staff_client, monkeypatch):
    product = ProductFactory(title="Buff Mug", price=Decimal("9.00"), stock=20)
    other_staff = StaffFactory()

    # While the edit request is being handled (after it has loaded the product),
    # someone else's stock change lands, as a checkout or adjustment might.
    load_product = ProductUpdateView.get_object

    def load_then_change_stock(view, *args, **kwargs):
        loaded = load_product(view, *args, **kwargs)
        change_stock(
            Product.objects.get(pk=loaded.pk),
            -3,
            kind=MovementKind.ADJUST,
            user=other_staff,
            reason="2 chipped, 1 lost",
        )
        return loaded

    monkeypatch.setattr(ProductUpdateView, "get_object", load_then_change_stock)

    response = staff_client.post(
        reverse("dashboard:product_edit", args=[product.pk]),
        {
            "title": "Buff Travel Mug",
            "category": product.category.pk,
            "description": "Keeps coffee hot.",
            "price": "11.50",
            "alt_text": "",
            "low_stock_threshold": "4",
            "is_active": "on",
            "stock": "999",  # not a field on the form: must be ignored
        },
    )

    assert response.status_code == 302
    product.refresh_from_db()
    # The other fields were saved...
    assert product.title == "Buff Travel Mug"
    assert product.description == "Keeps coffee hot."
    assert product.price == Decimal("11.50")
    assert product.low_stock_threshold == 4
    # ...but stock is exactly what the recorded change left: not 999, and not
    # the 20 the edit request loaded before the change.
    assert product.stock == 17
    movements = StockMovement.objects.filter(product=product)
    assert [(m.change, m.resulting_stock) for m in movements] == [(-3, 17)]
