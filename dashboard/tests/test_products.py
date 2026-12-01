"""Staff product add and edit pages (Phase 13).

The two TDD rules (upload validation, the edit form never writing stock) are in
``test_product_rules.py``; the service rules are in ``catalog/tests/test_services.py``.
"""

import html
import io
import re
from decimal import Decimal

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from PIL import Image

from accounts.tests.factories import StaffFactory, UserFactory
from cart.models import Cart, CartLine
from catalog.models import Category, Product
from catalog.tests.factories import ProductFactory
from orders.tests.factories import OrderFactory, OrderLineFactory
from stock.models import MovementKind, StockMovement

pytestmark = pytest.mark.django_db

CREATE_URL = "/dashboard/products/new/"


@pytest.fixture
def staff():
    return StaffFactory(first_name="Casey", last_name="Morgan")


@pytest.fixture
def staff_client(client, staff):
    client.force_login(staff)
    return client


def edit_url(product) -> str:
    return reverse("dashboard:product_edit", args=[product.pk])


def image_upload(image_format="PNG", size=(40, 30), name="photo.png", color=(69, 0, 18)):
    buffer = io.BytesIO()
    Image.new("RGB", size, color).save(buffer, format=image_format)
    return SimpleUploadedFile(name, buffer.getvalue())


def product_data(**overrides) -> dict:
    data = {
        "title": "Buff Cap",
        "category": Category.objects.get(name="Merchandise").pk,
        "description": "A maroon cap.",
        "price": "15.00",
        "alt_text": "",
        "low_stock_threshold": "5",
        "is_active": "on",
        "opening_stock": "0",
    }
    data.update(overrides)
    return {key: value for key, value in data.items() if value is not None}


def edit_data(product, **overrides) -> dict:
    data = {
        "title": product.title,
        "category": product.category.pk,
        "description": product.description,
        "price": str(product.price),
        "alt_text": product.alt_text,
        "low_stock_threshold": str(product.low_stock_threshold),
        "is_active": "on" if product.is_active else None,
    }
    data.update(overrides)
    return {key: value for key, value in data.items() if value is not None}


def stored_files(settings) -> set[str]:
    media = settings.MEDIA_ROOT
    if not media.exists():
        return set()
    return {str(p.relative_to(media)) for p in media.rglob("*") if p.is_file()}


def field_errors(response, field: str) -> str:
    match = re.search(rf'<div id="id_{field}_error">(.*?)</div>', response.content.decode(), re.S)
    return html.unescape(match.group(1)) if match else ""


def page_messages(response) -> list[str]:
    return [str(m) for m in response.context["messages"]]


def product_with_photo(staff_client, **overrides) -> Product:
    response = staff_client.post(
        CREATE_URL, product_data(image=image_upload(name="first.png"), **overrides)
    )
    assert response.status_code == 302
    return Product.objects.get(title=overrides.get("title", "Buff Cap"))


# --- The add page -------------------------------------------------------------------


def test_add_page_has_every_field_labelled_and_no_stock_field(staff_client):
    page = staff_client.get(CREATE_URL).content.decode()
    assert "<h1" in page and "Add product" in page
    assert 'enctype="multipart/form-data"' in page
    for field in (
        "title",
        "category",
        "description",
        "price",
        "image",
        "alt_text",
        "opening_stock",
        "low_stock_threshold",
        "is_active",
    ):
        assert f'<label for="id_{field}"' in page, field
    assert 'name="stock"' not in page
    assert 'accept="image/jpeg,image/png,image/webp"' in page
    assert "Choose a category" in page
    assert "remove_image" not in page  # nothing to remove yet
    assert "data-submit-once" in page


def test_add_with_opening_stock_records_one_receive(staff_client, staff):
    response = staff_client.post(CREATE_URL, product_data(opening_stock="12"))

    assert response.status_code == 302
    assert response.url == reverse("dashboard:product_list")
    product = Product.objects.get(title="Buff Cap")
    assert product.stock == 12
    assert product.price == Decimal("15.00")
    assert product.category.name == "Merchandise"
    movement = StockMovement.objects.get(product=product)
    assert (movement.change, movement.kind, movement.user) == (12, MovementKind.RECEIVE, staff)
    assert movement.reason == "Opening stock"

    followed = staff_client.get(response.url)
    assert "Added “Buff Cap”. Customers can see it in the catalog." in page_messages(followed)


def test_add_with_zero_opening_stock_records_nothing(staff_client):
    staff_client.post(CREATE_URL, product_data(opening_stock="0"))
    product = Product.objects.get(title="Buff Cap")
    assert product.stock == 0
    assert not StockMovement.objects.filter(product=product).exists()


def test_add_inactive_says_customers_cant_see_it(staff_client):
    response = staff_client.post(CREATE_URL, product_data(is_active=None), follow=True)
    assert not Product.objects.get(title="Buff Cap").is_active
    assert "It is inactive, so customers can't see or order it." in " ".join(
        page_messages(response)
    )


@pytest.mark.parametrize(
    ("overrides", "field", "message"),
    [
        ({"title": "  "}, "title", "Enter a title."),
        ({"category": ""}, "category", "Choose a category."),
        ({"price": ""}, "price", "Enter a price."),
        ({"price": "-1"}, "price", "Enter a price of 0.00 or more."),
        ({"price": "abc"}, "price", "Enter a price in dollars, e.g. 24.99."),
        ({"price": "1.999"}, "price", "at most 2 decimal places"),
        ({"price": "1000000"}, "price", "Enter a price below $1,000,000."),
        ({"low_stock_threshold": "-1"}, "low_stock_threshold", "Enter a threshold of 0 or more."),
        ({"low_stock_threshold": "10001"}, "low_stock_threshold", "at most 10,000"),
        ({"opening_stock": "-1"}, "opening_stock", "Enter 0 or more."),
        ({"opening_stock": "10001"}, "opening_stock", "Enter at most 10,000."),
        ({"opening_stock": ""}, "opening_stock", "0 if you have none yet"),
    ],
)
def test_add_form_errors(staff_client, overrides, field, message):
    response = staff_client.post(CREATE_URL, product_data(**overrides))
    assert response.status_code == 200
    assert message in field_errors(response, field)
    assert "Please fix the" in response.content.decode()
    assert not Product.objects.exists()
    assert not StockMovement.objects.exists()


def test_blank_alt_text_becomes_the_title(staff_client):
    staff_client.post(CREATE_URL, product_data(alt_text="   "))
    assert Product.objects.get(title="Buff Cap").alt_text == "Buff Cap"


def test_uploaded_photo_is_resized_stored_once_under_a_random_name(staff_client, settings):
    upload = image_upload("JPEG", size=(1600, 1200), name="../My Holiday Photo.png")
    staff_client.post(CREATE_URL, product_data(image=upload))

    product = Product.objects.get(title="Buff Cap")
    assert re.fullmatch(r"products/[0-9a-f]{32}\.jpg", product.image.name)
    assert stored_files(settings) == {product.image.name}  # the original isn't kept
    assert Image.open(settings.MEDIA_ROOT / product.image.name).size == (800, 600)


def test_photo_with_other_errors_is_not_stored(staff_client, settings):
    response = staff_client.post(CREATE_URL, product_data(title="", image=image_upload()))
    assert response.status_code == 200
    assert stored_files(settings) == set()
    assert "choose it again" in response.content.decode()


def test_damaged_photo_is_refused_at_the_field(staff_client, settings):
    data = image_upload("JPEG", size=(400, 300), name="cut.jpg").read()
    cut = SimpleUploadedFile("cut.jpg", data[: len(data) // 2])
    response = staff_client.post(CREATE_URL, product_data(image=cut))
    assert "damaged or incomplete" in field_errors(response, "image")
    assert not Product.objects.exists()
    assert stored_files(settings) == set()


def test_too_many_pixels_is_refused_at_the_field(staff_client, monkeypatch):
    monkeypatch.setattr("catalog.images.MAX_IMAGE_PIXELS", 1000)
    response = staff_client.post(CREATE_URL, product_data(image=image_upload(size=(40, 30))))
    assert "too many pixels" in field_errors(response, "image")


# --- The edit page ------------------------------------------------------------------


def test_edit_page_shows_stock_as_text_with_a_link_to_manage_it(staff_client):
    product = ProductFactory(title="Buff Mug", stock=3, low_stock_threshold=5)
    page = staff_client.get(edit_url(product)).content.decode()

    assert "Edit: Buff Mug" in page
    assert re.search(r"In stock now: <strong[^>]*>3</strong>", page)
    assert "Stock can't be edited here" in page
    assert reverse("dashboard:product_stock", args=[product.pk]) in page
    assert "<span>Low Stock</span>" in page
    assert 'name="stock"' not in page
    assert 'name="opening_stock"' not in page
    assert 'value="Buff Mug"' in page


def test_edit_unknown_product_is_404(staff_client):
    assert staff_client.get(reverse("dashboard:product_edit", args=[999999])).status_code == 404


def test_edit_shows_inactive_products_too(staff_client):
    product = ProductFactory(is_active=False)
    page = staff_client.get(edit_url(product)).content.decode()
    assert "<span>Inactive</span>" in page


def test_edit_saves_the_price_and_goes_back_to_the_list(staff_client):
    product = ProductFactory(title="Buff Mug", price=Decimal("9.00"))
    response = staff_client.post(edit_url(product), edit_data(product, price="12.50"))
    assert response.status_code == 302
    assert response.url == reverse("dashboard:product_list")
    product.refresh_from_db()
    assert product.price == Decimal("12.50")
    followed = staff_client.get(response.url)
    assert "Saved “Buff Mug”. Customers can see it in the catalog." in page_messages(followed)


def test_edit_with_errors_shows_the_saved_values_in_heading_and_badges(staff_client):
    product = ProductFactory(title="Buff Mug", is_active=True)
    response = staff_client.post(
        edit_url(product), edit_data(product, title="Renamed", price="", is_active=None)
    )
    page = response.content.decode()
    assert response.status_code == 200
    assert "Edit: Buff Mug" in page
    assert "<span>Inactive</span>" not in page  # not saved, so not shown
    product.refresh_from_db()
    assert (product.title, product.is_active) == ("Buff Mug", True)


def test_alt_text_that_was_the_title_follows_a_new_title(staff_client):
    product = ProductFactory(title="Buff Mug", alt_text="")
    assert product.alt_text == "Buff Mug"
    staff_client.post(edit_url(product), edit_data(product, title="Buff Travel Mug"))
    product.refresh_from_db()
    assert product.alt_text == "Buff Travel Mug"


def test_written_alt_text_is_kept_when_renaming(staff_client):
    product = ProductFactory(title="Buff Mug", alt_text="A maroon mug with a white logo")
    staff_client.post(edit_url(product), edit_data(product, title="Buff Travel Mug"))
    product.refresh_from_db()
    assert product.alt_text == "A maroon mug with a white logo"


def test_edit_shows_the_current_photo_with_its_alt_text(staff_client):
    product = product_with_photo(staff_client, alt_text="A maroon cap")
    page = staff_client.get(edit_url(product)).content.decode()
    assert f'src="/media/{product.image.name}"' in page
    assert 'alt="A maroon cap"' in page
    assert '<label for="id_remove_image"' in page


def test_replacing_the_photo_deletes_the_old_file_after_saving(
    staff_client, settings, django_capture_on_commit_callbacks
):
    product = product_with_photo(staff_client)
    old = product.image.name

    with django_capture_on_commit_callbacks(execute=True):
        response = staff_client.post(
            edit_url(product), edit_data(product, image=image_upload(color=(0, 0, 255)))
        )

    assert response.status_code == 302
    product.refresh_from_db()
    assert product.image.name != old
    assert stored_files(settings) == {product.image.name}


@pytest.mark.parametrize(
    "bad_upload",
    [
        lambda: SimpleUploadedFile("new.jpg", b"not a picture"),
        lambda: image_upload("GIF", name="new.gif"),
    ],
    ids=["renamed-text", "gif"],
)
def test_invalid_replacement_keeps_the_existing_photo(
    staff_client, settings, bad_upload, django_capture_on_commit_callbacks
):
    product = product_with_photo(staff_client)
    old = product.image.name

    with django_capture_on_commit_callbacks(execute=True):
        response = staff_client.post(
            edit_url(product), edit_data(product, title="Renamed", image=bad_upload())
        )

    assert response.status_code == 200
    assert "JPEG, PNG or WebP" in field_errors(response, "image")
    product.refresh_from_db()
    assert (product.title, product.image.name) == ("Buff Cap", old)
    assert stored_files(settings) == {old}
    # The page still shows the saved photo.
    assert f'src="/media/{old}"' in response.content.decode()


def test_valid_replacement_with_other_errors_stores_nothing(staff_client, settings):
    product = product_with_photo(staff_client)
    old = product.image.name
    response = staff_client.post(
        edit_url(product), edit_data(product, title="", image=image_upload())
    )
    assert response.status_code == 200
    assert stored_files(settings) == {old}
    assert f'src="/media/{old}"' in response.content.decode()


def test_removing_the_photo(staff_client, settings, django_capture_on_commit_callbacks):
    product = product_with_photo(staff_client)
    with django_capture_on_commit_callbacks(execute=True):
        staff_client.post(edit_url(product), edit_data(product, remove_image="on"))
    product.refresh_from_db()
    assert not product.image
    assert stored_files(settings) == set()


def test_removing_and_uploading_at_once_is_refused(staff_client, settings):
    product = product_with_photo(staff_client)
    old = product.image.name
    response = staff_client.post(
        edit_url(product), edit_data(product, remove_image="on", image=image_upload())
    )
    assert "not both" in field_errors(response, "remove_image")
    product.refresh_from_db()
    assert product.image.name == old
    assert stored_files(settings) == {old}


# --- Marking a product inactive -----------------------------------------------------


def test_marking_inactive_hides_it_from_customers_but_not_past_orders(client, staff):
    product = ProductFactory(title="Buff Scarf", description="Warm maroon scarf", stock=5)
    customer = UserFactory()
    Cart.objects.for_user(customer).add(product, 1)
    order = OrderFactory(user=customer)
    OrderLineFactory(order=order, product=product, product_name="Buff Scarf", quantity=2)

    client.force_login(staff)
    response = client.post(edit_url(product), edit_data(product, is_active=None), follow=True)
    assert "It is inactive, so customers can't see or order it." in " ".join(
        page_messages(response)
    )
    staff_order_page = client.get(
        reverse("dashboard:order_detail", args=[order.order_number])
    ).content.decode()
    assert "Buff Scarf" in staff_order_page

    client.force_login(customer)
    assert "Buff Scarf" not in client.get(reverse("catalog:index")).content.decode()
    search = client.get(reverse("catalog:index"), {"q": "scarf"}).content.decode()
    assert "Buff Scarf" not in search
    assert "No products match your search." in search
    assert "Buff Scarf" not in client.get(reverse("cart:detail")).content.decode()
    assert CartLine.objects.for_user(customer).item_count() == 0
    # The past order is unchanged.
    order_page = client.get(reverse("orders:detail", args=[order.order_number])).content.decode()
    assert "Buff Scarf" in order_page
    order.refresh_from_db()
    assert [line.quantity for line in order.lines.all()] == [2]
    # Stock wasn't touched.
    product.refresh_from_db()
    assert product.stock == 5


def test_reactivating_brings_it_back(client, staff):
    product = ProductFactory(title="Buff Scarf", is_active=False)
    client.force_login(staff)
    client.post(edit_url(product), edit_data(product, is_active="on"))
    assert "Buff Scarf" in client.get(reverse("catalog:index")).content.decode()


# --- Links and menu -----------------------------------------------------------------


def test_product_list_links_to_add_and_edit(staff_client):
    product = ProductFactory(title="Buff Mug")
    page = staff_client.get(reverse("dashboard:product_list")).content.decode()
    assert f'href="{CREATE_URL}"' in page
    assert f'href="{edit_url(product)}"' in page
    assert 'Edit<span class="sr-only"> Buff Mug</span>' in page


def test_stock_page_links_to_edit(staff_client):
    product = ProductFactory()
    page = staff_client.get(reverse("dashboard:product_stock", args=[product.pk])).content.decode()
    assert f'href="{edit_url(product)}"' in page


@pytest.mark.parametrize("page", ["list", "create", "edit", "stock"])
def test_products_menu_item_is_current_on_every_product_page(staff_client, page):
    product = ProductFactory()
    url = {
        "list": reverse("dashboard:product_list"),
        "create": CREATE_URL,
        "edit": edit_url(product),
        "stock": reverse("dashboard:product_stock", args=[product.pk]),
    }[page]
    html_page = staff_client.get(url).content.decode()
    current = re.search(r'<a href="([^"]+)" class="dash-link" aria-current="page">', html_page)
    assert current and current.group(1) == reverse("dashboard:product_list")


def test_add_and_edit_pages_refuse_put(staff_client):
    product = ProductFactory()
    assert staff_client.put(CREATE_URL).status_code == 405
    assert staff_client.put(edit_url(product)).status_code == 405
