"""The staff pickup page (Phase 10): markup and accessibility, CSRF, the
no-JavaScript and htmx workflows, the pause, and the code's privacy.

The three TDD rules are in ``test_pickup_rules.py``; the service in
``orders/tests/test_handover.py``.
"""

import logging
import re

import pytest
from django.test import Client
from django.urls import reverse
from django.views.debug import SafeExceptionReporterFilter

from accounts.tests.factories import StaffFactory, UserFactory
from catalog.tests.factories import ProductFactory
from dashboard.tests.test_pickup_rules import as_text, result_region
from orders.models import OrderStatus, OrderStatusChange, PickupFailure
from orders.services import PICKUP_FAILURE_LIMIT
from orders.tests.factories import OrderFactory, OrderLineFactory
from stock.models import StockMovement

pytestmark = pytest.mark.django_db

PICKUP = reverse("dashboard:pickup")
CONFIRM = reverse("dashboard:pickup_confirm")
CODE = "K7F29Q"
CODE_FORMS = ("K7F29Q", "K7F-29Q", "k7f29q", "k7f-29q")


@pytest.fixture
def staff():
    return StaffFactory(is_superuser=False, first_name="Casey", last_name="Morgan")


@pytest.fixture
def staff_client(client, staff):
    client.force_login(staff)
    return client


@pytest.fixture
def product():
    return ProductFactory(title="Buff Hoodie – Small", stock=5)


@pytest.fixture
def ready(product):
    customer = UserFactory(first_name="Sam", last_name="Chen")
    order = OrderFactory(user=customer, status=OrderStatus.READY, pickup_code=CODE)
    OrderLineFactory(order=order, product=product, quantity=2)
    return order


HTMX = {"HX-Request": "true"}


# --- The page ------------------------------------------------------------------------


def test_page_has_a_labelled_code_field_and_a_live_result_region(staff_client):
    response = staff_client.get(PICKUP)
    html = response.content.decode()

    assert response.status_code == 200
    assert '<label for="id_code"' in html and "Pickup code" in html
    assert 'aria-describedby="id_code_helptext"' in html
    assert "6 characters, e.g. K7F-29Q. Case and the hyphen don't matter." in html
    assert 'autocomplete="off"' in html and 'spellcheck="false"' in html
    # The result region stays in the page and is announced politely.
    assert re.search(r'<div id="pickup-result" aria-live="polite"', html)
    assert 'method="post"' in html and f'action="{PICKUP}"' in html
    assert f'hx-post="{PICKUP}"' in html and 'hx-target="#pickup-result"' in html
    assert 'type="submit" class="btn-primary w-full" id="check-button"' in html


def test_page_is_in_the_menu_and_never_cached(staff_client):
    response = staff_client.get(PICKUP)
    html = response.content.decode()

    assert re.search(rf'<a href="{PICKUP}" class="dash-link" aria-current="page">', html)
    cache = response.headers["Cache-Control"]
    assert "no-store" in cache and "no-cache" in cache


def test_focus_moves_to_the_result_heading_when_the_button_is_swapped_away(staff_client, ready):
    page = staff_client.get(PICKUP).content.decode()
    assert "document.getElementById('pickup-result-heading')?.focus()" in page
    assert "document.getElementById('id_code').value = ''" in page  # cleared after a handover

    for typed in (CODE, "ABC-234"):  # a preview and a refusal
        result = staff_client.post(PICKUP, {"code": typed}, headers=HTMX).content.decode()
        assert '<h2 id="pickup-result-heading" tabindex="-1"' in result


def test_states_are_given_in_words_with_an_icon_not_colour_alone(staff_client, ready):
    preview = staff_client.post(PICKUP, {"code": CODE}, headers=HTMX).content.decode()
    refusal = staff_client.post(PICKUP, {"code": "ABC-234"}, headers=HTMX).content.decode()

    assert "Ready to hand over" in preview and 'aria-hidden="true"' in preview
    assert "Not found." in refusal and 'aria-hidden="true"' in refusal


def test_blank_code_is_a_form_error_and_counts_nothing(staff_client):
    response = staff_client.post(PICKUP, {"code": "   "})

    assert response.status_code == 200
    html = response.content.decode()
    assert "Enter the pickup code." in html
    assert 'aria-invalid="true"' in html
    assert not PickupFailure.objects.exists()


def test_dashboard_home_and_ready_order_page_link_to_pickup(staff_client, ready):
    home = staff_client.get(reverse("dashboard:home")).content.decode()
    order_page = staff_client.get(
        reverse("dashboard:order_detail", args=[ready.order_number])
    ).content.decode()

    assert f'href="{PICKUP}"' in home
    assert f'href="{PICKUP}"' in order_page.split('id="handover-note"', 1)[1]


# --- CSRF: each endpoint enforces it on its own ----------------------------------------


@pytest.mark.parametrize("url", [PICKUP, CONFIRM], ids=["check", "confirm"])
def test_both_endpoints_refuse_a_post_without_the_csrf_token(staff, ready, url):
    csrf_client = Client(enforce_csrf_checks=True)
    csrf_client.force_login(staff)

    refused = csrf_client.post(url, {"code": CODE})
    assert refused.status_code == 403

    csrf_client.get(PICKUP)  # sets the CSRF cookie
    token = csrf_client.cookies["csrftoken"].value
    allowed = csrf_client.post(url, {"code": CODE, "csrfmiddlewaretoken": token})
    assert allowed.status_code in (200, 302)


# --- The whole workflow without JavaScript ---------------------------------------------


def test_no_javascript_workflow_from_code_to_handover(staff_client, staff, ready, product):
    # 1. Type the code: the page comes back with the preview.
    preview = staff_client.post(PICKUP, {"code": "k7f-29q"})
    assert preview.status_code == 200
    html = result_region(preview)
    assert "Sam Chen" in html
    form = html.split('id="pickup-preview"', 1)[1]
    assert f'action="{CONFIRM}"' in form
    hidden = re.search(r'<input type="hidden" name="code" value="([^"]*)">', form).group(1)

    # 2. Confirm Handover: a redirect back to the empty pickup page.
    confirmed = staff_client.post(CONFIRM, {"code": hidden})
    assert confirmed.status_code == 302
    assert confirmed["Location"] == PICKUP

    # 3. The page says so in the status message region, ready for the next code.
    page = staff_client.get(PICKUP).content.decode()
    assert f"Handed over. Order {ready.order_number} for Sam Chen is now Picked Up." in as_text(
        page
    )
    assert 'role="status"' in page
    assert re.search(r'<input type="text" name="code"(?![^>]*value=)', page)

    ready.refresh_from_db()
    assert ready.status == OrderStatus.PICKED_UP
    change = OrderStatusChange.objects.get(order=ready)
    assert change.changed_by == staff
    product.refresh_from_db()
    assert product.stock == 5
    assert not StockMovement.objects.filter(order=ready).exists()


def test_staff_order_page_shows_the_handover_in_its_history(staff_client, ready):
    staff_client.post(CONFIRM, {"code": CODE})

    page = staff_client.get(reverse("dashboard:order_detail", args=[ready.order_number]))
    html = page.content.decode()
    history = as_text(html.split('id="status-history"', 1)[1])
    assert "Ready for Pick Up → to Picked Up" in history  # the arrow is hidden from readers
    assert "Casey Morgan (staff)" in history
    assert "Pickup code checked at handover" in history
    assert 'id="closed-note"' in html
    assert 'id="advance-button"' not in html and 'id="cancel-button"' not in html


# --- htmx ----------------------------------------------------------------------------


def test_htmx_confirm_returns_the_handed_over_result(staff_client, ready):
    response = staff_client.post(CONFIRM, {"code": "K7F-29Q"}, headers=HTMX)

    assert response.status_code == 200
    html = response.content.decode()
    assert "<html" not in html
    assert "data-handed-over" in html
    assert f"Handed over. Order {ready.order_number} for Sam Chen is now Picked Up." in as_text(
        html
    )
    assert "Confirm Handover" not in html


def test_htmx_preview_confirm_button_posts_to_confirm_and_disables_itself(staff_client, ready):
    html = staff_client.post(PICKUP, {"code": CODE}, headers=HTMX).content.decode()

    assert f'hx-post="{CONFIRM}"' in html
    assert 'hx-disabled-elt="find button"' in html
    assert 'type="submit" class="btn-primary w-full" id="confirm-handover-button"' in html


@pytest.mark.parametrize("htmx", [False, True], ids=["plain-post", "htmx"])
def test_refused_confirm_shows_why_on_a_normal_page(staff_client, htmx):
    order = OrderFactory(status=OrderStatus.PREPARING, pickup_code=CODE)
    response = staff_client.post(CONFIRM, {"code": CODE}, headers=HTMX if htmx else {})

    assert response.status_code == 200
    assert f"Not ready yet. Order {order.order_number} is Preparing." in as_text(
        result_region(response)
    )


@pytest.mark.parametrize("url", [PICKUP, CONFIRM], ids=["check", "confirm"])
@pytest.mark.parametrize("htmx", [False, True], ids=["plain-post", "htmx"])
def test_blank_code_is_reported_in_the_swapped_region_too(staff_client, url, htmx):
    response = staff_client.post(url, {"code": "  "}, headers=HTMX if htmx else {})

    assert response.status_code == 200
    shown = result_region(response) if htmx else response.content.decode()
    assert "Enter the pickup code." in shown
    if htmx:
        assert "Nothing was checked." in shown
        assert '<h2 id="pickup-result-heading" tabindex="-1"' in shown
    assert not PickupFailure.objects.exists()


# --- The order changes between the preview and Confirm Handover ----------------------


def test_order_undone_between_preview_and_confirm(staff_client, ready, product):
    assert "Confirm Handover" in staff_client.post(PICKUP, {"code": CODE}).content.decode()
    colleague = Client()
    colleague.force_login(StaffFactory())
    colleague.post(
        reverse("dashboard:order_undo", args=[ready.order_number]),
        {"status": OrderStatus.READY},
    )

    response = staff_client.post(CONFIRM, {"code": CODE})

    assert response.status_code == 200
    assert f"Not ready yet. Order {ready.order_number} is Preparing." in as_text(
        result_region(response)
    )
    ready.refresh_from_db()
    assert ready.status == OrderStatus.PREPARING
    product.refresh_from_db()
    assert product.stock == 5


def test_order_cancelled_between_preview_and_confirm(staff_client, ready, product):
    staff_client.post(PICKUP, {"code": CODE})
    staff_client.post(
        reverse("dashboard:order_cancel", args=[ready.order_number]),
        {"status": OrderStatus.READY, "reason": "Customer called to cancel"},
    )

    response = staff_client.post(CONFIRM, {"code": CODE})

    assert "Cancelled. Order" in as_text(result_region(response))
    product.refresh_from_db()
    assert product.stock == 7  # the cancel restored it once; the refused handover did nothing
    assert StockMovement.objects.filter(order=ready).count() == 1


# --- After handover, through the real pages -------------------------------------------


def test_picked_up_order_refuses_staff_cancel_staff_undo_and_customer_cancel(
    staff_client, ready, product
):
    staff_client.post(CONFIRM, {"code": CODE})
    number = ready.order_number

    cancel = staff_client.post(
        reverse("dashboard:order_cancel", args=[number]),
        {"status": OrderStatus.PICKED_UP, "reason": "Oops"},
        follow=True,
    )
    undo = staff_client.post(
        reverse("dashboard:order_undo", args=[number]),
        {"status": OrderStatus.PICKED_UP},
        follow=True,
    )
    customer = Client()
    customer.force_login(ready.user)
    customer_cancel = customer.post(reverse("orders:cancel", args=[number]), follow=True)

    assert f"Order {number} has been picked up, so it can't be cancelled." in as_text(
        cancel.content.decode()
    )
    assert f"Order {number} is Picked Up, so it can't be changed." in as_text(undo.content.decode())
    assert customer_cancel.status_code == 200
    ready.refresh_from_db()
    assert ready.status == OrderStatus.PICKED_UP
    assert OrderStatusChange.objects.filter(order=ready).count() == 1
    product.refresh_from_db()
    assert product.stock == 5
    assert not StockMovement.objects.filter(order=ready).exists()


# --- The pause ------------------------------------------------------------------------


def pause(client):
    for _ in range(PICKUP_FAILURE_LIMIT):
        client.post(PICKUP, {"code": "ABC-234"})


def test_paused_without_javascript_is_429_with_the_reason(staff_client, ready):
    pause(staff_client)

    response = staff_client.post(PICKUP, {"code": CODE})

    assert response.status_code == 429
    text = as_text(result_region(response))
    assert "Too many codes that didn't work." in text
    assert "Sam Chen" not in text and "Confirm Handover" not in text


def test_paused_with_htmx_is_200_so_the_message_is_swapped_in(staff_client, ready):
    pause(staff_client)

    for url in (PICKUP, CONFIRM):
        response = staff_client.post(url, {"code": CODE}, headers=HTMX)
        assert response.status_code == 200
        assert "Too many codes that didn't work." in as_text(response.content.decode())
    ready.refresh_from_db()
    assert ready.status == OrderStatus.READY


# --- The code never leaves the request body --------------------------------------------


URL_ATTRIBUTES = re.compile(r'(?:href|action|src|hx-get|hx-post|hx-push-url)="([^"]*)"')


def assert_no_code_in_urls(response):
    urls = URL_ATTRIBUTES.findall(response.content.decode())
    urls.append(response.headers.get("Location", ""))
    urls.append(response.headers.get("HX-Push-Url", ""))
    urls.append(response.headers.get("HX-Redirect", ""))
    for url in urls:
        assert not any(form.lower() in url.lower() for form in CODE_FORMS), url


def test_the_code_never_appears_in_a_url_or_a_log_line(staff_client, ready, caplog):
    other = OrderFactory(status=OrderStatus.CANCELLED, pickup_code="ABC234")
    with caplog.at_level(logging.DEBUG):
        responses = [
            staff_client.get(PICKUP),
            staff_client.post(PICKUP, {"code": "k7f-29q"}),
            staff_client.post(PICKUP, {"code": "k7f-29q"}, headers=HTMX),
            staff_client.post(PICKUP, {"code": "ABC-234"}),
            staff_client.post(CONFIRM, {"code": "K7F-29Q"}),
            staff_client.post(CONFIRM, {"code": "K7F-29Q"}),  # already used
            staff_client.post(CONFIRM, {"code": "K7F-29Q"}, headers=HTMX),
        ]
        for _ in range(PICKUP_FAILURE_LIMIT):  # into the pause, which is logged
            responses.append(staff_client.post(PICKUP, {"code": "K7F-29Q"}))
        responses.append(
            staff_client.get(reverse("dashboard:order_detail", args=[other.order_number]))
        )

    for response in responses:
        assert_no_code_in_urls(response)
    assert any(r.levelno == logging.WARNING for r in caplog.records)  # the pause and the 429s
    for record in caplog.records:
        text = f"{record.getMessage()} {record.args!r}".lower()
        for form in CODE_FORMS + ("abc234", "abc-234"):
            assert form.lower() not in text, record.getMessage()


@pytest.mark.parametrize("url", [PICKUP, CONFIRM], ids=["check", "confirm"])
def test_the_code_is_masked_in_exception_reports(staff_client, ready, url):
    response = staff_client.post(url, {"code": "K7F-29Q"})

    request = response.wsgi_request
    assert tuple(request.sensitive_post_parameters) == ("code",)
    post = SafeExceptionReporterFilter().get_post_parameters(request)
    assert post["code"] == SafeExceptionReporterFilter.cleansed_substitute
