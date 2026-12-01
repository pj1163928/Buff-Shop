"""Order history, the order page's status history, and customer cancel, through the test client."""

import uuid
from datetime import timedelta
from decimal import Decimal

import pytest
from django.urls import reverse
from django.utils import timezone

from accounts.tests.factories import StaffFactory, UserFactory
from cart.tests.factories import CartFactory, CartLineFactory
from catalog.tests.factories import ProductFactory
from orders.models import Order, OrderStatus, OrderStatusChange
from orders.services import change_status, place_order
from orders.tests.factories import OrderFactory, OrderLineFactory
from orders.transitions import Actor
from stock.models import MovementKind, StockMovement

pytestmark = pytest.mark.django_db

HISTORY = reverse("orders:list")


@pytest.fixture
def customer(client):
    user = UserFactory()
    client.force_login(user)
    return user


def cancel_url(order):
    return reverse("orders:cancel", args=[order.order_number])


def detail_url(order):
    return reverse("orders:detail", args=[order.order_number])


def placed_order(user, product, quantity):
    CartLineFactory(cart=CartFactory(user=user), product=product, quantity=quantity)
    return place_order(user, submission_token=uuid.uuid4()).order


# --- Login and privacy ------------------------------------------------------------------


@pytest.mark.parametrize("method", ["get", "post"])
def test_history_and_cancel_need_login(client, method):
    order = OrderFactory()
    for url in (HISTORY, cancel_url(order)):
        response = getattr(client, method)(url)
        if url == HISTORY and method == "post":
            assert response.status_code in (302, 405)
            continue
        assert response.status_code == 302
        assert response.url.startswith(reverse("accounts:login"))
    order.refresh_from_db()
    assert order.status == OrderStatus.PLACED


@pytest.mark.parametrize("method", ["get", "post"])
def test_another_users_cancel_action_is_not_found_and_changes_nothing(client, customer, method):
    order = OrderFactory()  # someone else's
    OrderLineFactory(order=order, quantity=1)

    response = getattr(client, method)(cancel_url(order))

    assert response.status_code == 404
    order.refresh_from_db()
    assert order.status == OrderStatus.PLACED
    assert not OrderStatusChange.objects.exists()
    assert not StockMovement.objects.exists()


def test_history_lists_only_my_orders(client, customer):
    mine = OrderFactory(user=customer)
    theirs = OrderFactory()
    html = client.get(HISTORY).content.decode()
    assert mine.order_number in html
    assert theirs.order_number not in html


def test_history_never_shows_pickup_codes(client, customer):
    order = OrderFactory(user=customer)
    html = client.get(HISTORY).content.decode()
    assert order.pickup_code not in html
    assert order.pickup_code_display not in html


# --- Order history ----------------------------------------------------------------------------


def test_history_shows_date_items_total_and_status_newest_first(client, customer):
    now = timezone.now()
    older = OrderFactory(user=customer, placed_at=now - timedelta(days=3))
    OrderLineFactory(
        order=older, product_name="Buff Hoodie – Medium", unit_price="44.99", quantity=2
    )
    newer = OrderFactory(user=customer, placed_at=now, status=OrderStatus.READY)
    OrderLineFactory(order=newer, product_name="Chemistry Lab Kit", unit_price="65.00", quantity=1)

    html = client.get(HISTORY).content.decode()

    assert html.index(newer.order_number) < html.index(older.order_number)
    assert f'href="{detail_url(older)}"' in html
    assert "2 × Buff Hoodie – Medium" in html
    assert "1 × Chemistry Lab Kit" in html
    assert "$89.98" in html and "$65.00" in html
    assert "Ready for Pick Up" in html and ">Placed<" in html
    # The <time datetime> attribute, in the shop's local time (as the page shows it).
    assert timezone.localtime(older.placed_at).strftime("%Y-%m-%d") in html


def test_history_says_who_cancelled(client, customer):
    order = OrderFactory(user=customer)
    change_status(order, OrderStatus.CANCELLED, actor=Actor.CUSTOMER, user=customer)
    store = OrderFactory(user=customer)
    change_status(
        store, OrderStatus.CANCELLED, actor=Actor.STAFF, user=StaffFactory(), reason="Out of print"
    )
    html = client.get(HISTORY).content.decode()
    assert "Cancelled by customer" in html
    assert "Cancelled by store: Out of print" in html


def test_history_is_paginated_ten_per_page(client, customer):
    for _ in range(11):
        OrderFactory(user=customer)
    first = client.get(HISTORY)
    second = client.get(HISTORY, {"page": 2})
    assert len(first.context["orders"]) == 10
    assert len(second.context["orders"]) == 1
    assert "Page 1 of 2" in first.content.decode()


def test_history_with_no_orders_points_to_the_catalog(client, customer):
    html = client.get(HISTORY).content.decode()
    assert "You haven't placed any orders yet." in html
    assert f'href="{reverse("catalog:index")}"' in html


def test_history_query_count_does_not_grow_with_orders(
    client, customer, django_assert_max_num_queries
):
    for _ in range(8):
        OrderLineFactory(order=OrderFactory(user=customer))
    with django_assert_max_num_queries(8):
        client.get(HISTORY)


def test_header_links_to_my_orders(client, customer):
    html = client.get(reverse("catalog:index")).content.decode()
    assert f'href="{HISTORY}"' in html
    assert "My orders" in html


# --- The order page ---------------------------------------------------------------------------


def test_a_placed_order_offers_cancel_and_shows_its_history(client, customer):
    order = OrderFactory(user=customer)
    html = client.get(detail_url(order)).content.decode()
    assert f'href="{cancel_url(order)}"' in html
    assert 'id="status-history"' in html
    assert "by you" in html
    assert order.pickup_code_display in html


@pytest.mark.parametrize(
    "status", [OrderStatus.PREPARING, OrderStatus.READY, OrderStatus.PICKED_UP]
)
def test_cancel_is_offered_only_while_placed(client, customer, status):
    order = OrderFactory(user=customer, status=status)
    html = client.get(detail_url(order)).content.decode()
    assert cancel_url(order) not in html


def test_order_page_history_lists_each_change_oldest_first_without_staff_names(client, customer):
    staff = StaffFactory(first_name="Casey", last_name="Morgan")
    order = OrderFactory(user=customer)
    change_status(order, OrderStatus.PREPARING, actor=Actor.STAFF, user=staff)
    change_status(order, OrderStatus.READY, actor=Actor.STAFF, user=staff)

    html = client.get(detail_url(order)).content.decode()
    history = html[html.index('id="status-history"') :]

    assert (
        history.index(">Placed<")
        < history.index(">Preparing<")
        < history.index(">Ready for Pick Up<")
    )
    assert history.count("by Buff Shop") == 2
    assert "Casey" not in html and "Morgan" not in html


def test_a_cancelled_order_says_so_and_hides_its_pickup_code(client, customer):
    order = OrderFactory(user=customer)
    change_status(order, OrderStatus.CANCELLED, actor=Actor.CUSTOMER, user=customer)

    html = client.get(detail_url(order)).content.decode()

    assert 'id="order-status">Cancelled by customer<' in html
    assert order.pickup_code_display not in html
    assert reverse("orders:qr", args=[order.order_number]) not in html
    assert "nothing to collect" in html
    assert "you don't owe anything" in html


def test_a_store_cancelled_order_shows_the_reason(client, customer):
    order = OrderFactory(user=customer, status=OrderStatus.PREPARING)
    change_status(
        order, OrderStatus.CANCELLED, actor=Actor.STAFF, user=StaffFactory(), reason="Out of print"
    )
    html = client.get(detail_url(order)).content.decode()
    assert 'id="order-status">Cancelled by store: Out of print<' in html
    assert "Reason: Out of print" in html


# --- Customer cancel --------------------------------------------------------------------------


def test_cancel_page_asks_before_cancelling(client, customer):
    kit = ProductFactory(title="Chemistry Lab Kit", price=Decimal("65.00"), stock=4)
    order = placed_order(customer, kit, 1)

    response = client.get(cancel_url(order))

    html = response.content.decode()
    assert response.status_code == 200
    assert f"Cancel order {order.order_number}?" in html
    assert "1 × Chemistry Lab Kit" in html
    assert "Yes, cancel this order" in html
    assert f'href="{detail_url(order)}"' in html  # "Keep my order"
    order.refresh_from_db()
    assert order.status == OrderStatus.PLACED  # GET changes nothing


def test_cancelling_restores_stock_and_says_so(client, customer):
    kit = ProductFactory(stock=4)
    order = placed_order(customer, kit, 3)

    response = client.post(cancel_url(order), follow=True)

    assert response.redirect_chain == [(detail_url(order), 302)]
    html = response.content.decode()
    assert f"Order {order.order_number} is cancelled. You don&#x27;t owe anything for it." in html
    assert 'id="order-status">Cancelled by customer<' in html
    order.refresh_from_db()
    kit.refresh_from_db()
    assert order.status == OrderStatus.CANCELLED
    assert kit.stock == 4
    assert StockMovement.objects.filter(order=order, kind=MovementKind.CANCEL).count() == 1
    change = OrderStatusChange.objects.get(order=order)
    assert change.changed_by == customer


def test_cancelling_twice_cancels_once(client, customer):
    kit = ProductFactory(stock=4)
    order = placed_order(customer, kit, 3)

    client.post(cancel_url(order))
    response = client.post(cancel_url(order), follow=True)

    assert f"Order {order.order_number} is already cancelled." in response.content.decode()
    kit.refresh_from_db()
    assert kit.stock == 4
    assert OrderStatusChange.objects.filter(order=order).count() == 1


@pytest.mark.parametrize("method", ["get", "post"])
@pytest.mark.parametrize(
    "status", [OrderStatus.PREPARING, OrderStatus.READY, OrderStatus.PICKED_UP]
)
def test_cancel_is_refused_once_staff_have_started(client, customer, method, status):
    order = OrderFactory(user=customer, status=status)

    response = getattr(client, method)(cancel_url(order), follow=True)

    assert response.redirect_chain == [(detail_url(order), 302)]
    html = response.content.decode()
    assert f"Order {order.order_number} can&#x27;t be cancelled now: it is {status.label}." in html
    order.refresh_from_db()
    assert order.status == status
    assert not OrderStatusChange.objects.exists()


def test_get_on_a_cancelled_order_says_it_is_already_cancelled(client, customer):
    order = OrderFactory(user=customer, status=OrderStatus.CANCELLED)
    response = client.get(cancel_url(order), follow=True)
    assert f"Order {order.order_number} is already cancelled." in response.content.decode()


def test_a_cancel_that_loses_a_race_is_explained(client, customer, monkeypatch):
    """Staff start preparing between the page loading the order and the cancel's UPDATE."""
    order = OrderFactory(user=customer)
    staff = StaffFactory()
    real_change_status = change_status

    def staff_get_there_first(order, *args, **kwargs):
        real_change_status(
            Order.objects.get(pk=order.pk), OrderStatus.PREPARING, actor=Actor.STAFF, user=staff
        )
        return real_change_status(order, *args, **kwargs)

    monkeypatch.setattr("orders.views.change_status", staff_get_there_first)
    response = client.post(cancel_url(order), follow=True)

    assert "can&#x27;t be cancelled now: it is Preparing." in response.content.decode()
    order.refresh_from_db()
    assert order.status == OrderStatus.PREPARING


def test_cancel_has_no_other_methods(client, customer):
    order = OrderFactory(user=customer)
    assert client.put(cancel_url(order)).status_code == 405
