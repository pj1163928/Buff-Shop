"""The Place Order button, the confirmation page and the QR image, through the test client."""

import io
import re
import uuid
from decimal import Decimal

import pytest
from django.urls import reverse
from PIL import Image

from accounts.tests.factories import UserFactory
from cart.tests.factories import CartFactory, CartLineFactory
from catalog.tests.factories import ProductFactory
from orders.forms import OUT_OF_DATE
from orders.models import Order
from orders.tests.factories import OrderFactory, OrderLineFactory

pytestmark = pytest.mark.django_db

PLACE = reverse("orders:place")


@pytest.fixture
def customer(client):
    user = UserFactory(first_name="Alex")
    client.force_login(user)
    return user


def fill_cart(user, *items):
    cart = CartFactory(user=user)
    for product, quantity in items:
        CartLineFactory(cart=cart, product=product, quantity=quantity)
    return cart


def token_on_cart_page(client) -> str:
    html = client.get(reverse("cart:detail")).content.decode()
    return re.search(r'name="token" value="([0-9a-f-]+)"', html).group(1)


# --- Login and methods ----------------------------------------------------------


def test_placing_an_order_needs_login(client):
    response = client.post(PLACE, {"token": uuid.uuid4()})
    assert response.status_code == 302
    assert response.url.startswith(reverse("accounts:login"))
    assert not Order.objects.exists()


def test_place_is_post_only(client, customer):
    assert client.get(PLACE).status_code == 405


@pytest.mark.parametrize("name", ["orders:detail", "orders:qr"])
def test_order_pages_need_login(client, name):
    order = OrderFactory()
    response = client.get(reverse(name, args=[order.order_number]))
    assert response.status_code == 302
    assert response.url.startswith(reverse("accounts:login"))


@pytest.mark.parametrize("name", ["orders:detail", "orders:qr"])
def test_another_users_order_and_its_qr_are_not_found(client, customer, name):
    order = OrderFactory()  # someone else's
    assert client.get(reverse(name, args=[order.order_number])).status_code == 404


@pytest.mark.parametrize("name", ["orders:detail", "orders:qr"])
def test_staff_also_get_not_found_for_a_customers_order_here(client, name):
    from accounts.tests.factories import StaffFactory

    client.force_login(StaffFactory())
    order = OrderFactory()
    assert client.get(reverse(name, args=[order.order_number])).status_code == 404


def test_an_unknown_order_number_is_not_found(client, customer):
    assert client.get("/orders/BUF-2026-99999/").status_code == 404
    assert client.get("/orders/not-an-order/").status_code == 404


# --- The cart page's button ----------------------------------------------------------


def test_cart_page_has_the_place_order_button_with_a_fresh_token(client, customer):
    fill_cart(customer, (ProductFactory(), 1))
    html = client.get(reverse("cart:detail")).content.decode()

    assert "Place Order (Pay at Pickup)" in html
    assert f'action="{PLACE}"' in html
    assert "data-submit-once" in html  # disabled after the first click
    assert token_on_cart_page(client) != token_on_cart_page(client)


def test_an_empty_cart_has_no_place_order_button(client, customer):
    html = client.get(reverse("cart:detail")).content.decode()
    assert "Place Order (Pay at Pickup)" not in html
    assert f'action="{PLACE}"' not in html


def test_cart_htmx_update_keeps_the_place_order_button(client, customer):
    product = ProductFactory(stock=9)
    fill_cart(customer, (product, 1))
    response = client.post(
        reverse("cart:line", args=[product.pk]), {"quantity": 2}, HTTP_HX_REQUEST="true"
    )
    assert "Place Order (Pay at Pickup)" in response.content.decode()


# --- Placing an order ------------------------------------------------------------------


def test_placing_an_order_lands_on_its_confirmation(client, customer):
    hoodie = ProductFactory(title="Buff Hoodie – Medium", price=Decimal("44.99"), stock=3)
    fill_cart(customer, (hoodie, 2))

    response = client.post(PLACE, {"token": token_on_cart_page(client)}, follow=True)

    order = Order.objects.get()
    assert response.redirect_chain == [(reverse("orders:detail", args=[order.order_number]), 302)]
    html = response.content.decode()
    assert f"Order {order.order_number} is placed. Pay $89.98 in person" in html
    assert f"Order {order.order_number}</h1>" in html
    assert order.pickup_code_display in html
    assert f'src="{reverse("orders:qr", args=[order.order_number])}"' in html
    assert f'alt="QR code for pickup code {order.pickup_code_display}"' in html
    assert "Buff Hoodie – Medium" in html
    assert 'id="order-total" class="px-4 py-3 text-right">$89.98<' in html
    assert 'id="order-status">Placed<' in html
    assert 'Cart (<span id="cart-count">0</span>' in html  # the cart is empty now


def test_repeat_submit_says_the_order_was_already_placed(client, customer):
    fill_cart(customer, (ProductFactory(), 1))
    token = token_on_cart_page(client)
    client.post(PLACE, {"token": token})

    response = client.post(PLACE, {"token": token}, follow=True)

    order = Order.objects.get()
    assert f"You already placed order {order.order_number}" in response.content.decode()


def test_short_items_show_the_cart_again_with_an_alert(client, customer):
    fill_cart(customer, (ProductFactory(title="Kit", stock=1), 2))

    response = client.post(PLACE, {"token": uuid.uuid4()})

    html = response.content.decode()
    assert response.templates[0].name == "cart/detail.html"
    assert 'id="checkout-errors" role="alert"' in html
    assert "Your order wasn't placed. There isn't enough stock for this item:" in html
    assert "Kit: you asked for 2, only 1 left." in html
    assert "Nothing was ordered and your cart hasn't changed." in html
    assert "Place Order (Pay at Pickup)" in html  # can try again after fixing it


def test_several_short_items_are_counted_in_the_alert(client, customer):
    fill_cart(customer, (ProductFactory(stock=0), 1), (ProductFactory(stock=0), 1))
    html = client.post(PLACE, {"token": uuid.uuid4()}).content.decode()
    assert "There isn't enough stock for these 2 items:" in html


def test_empty_cart_is_sent_back_with_a_message(client, customer):
    response = client.post(PLACE, {"token": uuid.uuid4()}, follow=True)
    assert response.redirect_chain == [(reverse("cart:detail"), 302)]
    assert "Your cart is empty, so there was nothing to order." in response.content.decode()


@pytest.mark.parametrize("data", [{}, {"token": "not-a-token"}])
def test_a_missing_or_broken_token_is_refused(client, customer, data):
    fill_cart(customer, (ProductFactory(), 1))
    response = client.post(PLACE, data, follow=True)
    assert response.redirect_chain == [(reverse("cart:detail"), 302)]
    assert OUT_OF_DATE.replace("'", "&#x27;") in response.content.decode()
    assert not Order.objects.exists()


def test_a_token_from_another_users_order_is_out_of_date(client, customer):
    someone_else = OrderFactory()
    fill_cart(customer, (ProductFactory(), 1))
    response = client.post(PLACE, {"token": someone_else.submission_token}, follow=True)
    assert response.redirect_chain == [(reverse("cart:detail"), 302)]
    assert Order.objects.count() == 1


# --- The order page and QR -----------------------------------------------------------


def test_order_page_shows_snapshot_prices_not_current_ones(client, customer):
    product = ProductFactory(title="Kit", price=Decimal("10.00"))
    order = OrderFactory(user=customer)
    OrderLineFactory(order=order, product=product, quantity=3)
    product.price = Decimal("99.00")
    product.save()

    html = client.get(reverse("orders:detail", args=[order.order_number])).content.decode()

    assert "$30.00" in html
    assert "$99.00" not in html


@pytest.mark.parametrize("name", ["orders:detail", "orders:qr"])
def test_pages_with_the_pickup_code_are_never_cached(client, customer, name):
    order = OrderFactory(user=customer)
    response = client.get(reverse(name, args=[order.order_number]))
    cache_control = response["Cache-Control"]
    assert "no-store" in cache_control
    assert "private" in cache_control


def test_qr_is_a_png_of_the_customers_own_order(client, customer):
    order = OrderFactory(user=customer)
    response = client.get(reverse("orders:qr", args=[order.order_number]))
    assert response.status_code == 200
    assert response["Content-Type"] == "image/png"
    assert Image.open(io.BytesIO(response.content)).size == (290, 290)
