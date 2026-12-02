"""The staff alert pop-up (Phase 15): counts, rules beyond the three TDD ones,
the signed snapshot, the 204 poll, the buttons with and without htmx, the
live region, and the per-staff state.

The three TDD rules are in ``test_alert_rules.py``; threads in
``test_alert_concurrency.py``.
"""

import re
from datetime import UTC, datetime
from html import escape
from zoneinfo import ZoneInfo

import pytest
from django.conf import settings as django_settings
from django.core import signing
from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, transaction
from django.urls import reverse

from accounts.tests.factories import StaffFactory, SuperuserFactory, UserFactory
from catalog.models import Product, StockStatus, stock_status
from catalog.tests.factories import ProductFactory
from dashboard import alerts
from dashboard.alerts import AlertCounts, AlertDisplay
from dashboard.models import AlertState
from dashboard.tests.test_alert_rules import Clock, alert_html, is_shown, press
from dashboard.views import ALERT_CHANGED
from orders.models import Order, OrderStatus
from orders.tests.factories import OrderFactory

pytestmark = pytest.mark.django_db

HOME = reverse("dashboard:home")
POLL = reverse("dashboard:alerts")
DISMISS = reverse("dashboard:alerts_dismiss")
SNOOZE = reverse("dashboard:alerts_snooze")
RESUME = reverse("dashboard:alerts_resume")
HTMX = {"HTTP_HX_REQUEST": "true"}
CHICAGO = ZoneInfo("America/Chicago")


@pytest.fixture
def clock(monkeypatch):
    clock = Clock(datetime(2026, 12, 1, 16, 0, tzinfo=UTC))  # 10:00 AM in the shop
    monkeypatch.setattr("django.utils.timezone.now", clock)
    return clock


@pytest.fixture
def staff():
    return StaffFactory(is_superuser=False, first_name="Casey")


@pytest.fixture
def staff_client(client, staff):
    client.force_login(staff)
    return client


def orders(n: int, status=OrderStatus.PLACED) -> None:
    for _ in range(n):
        OrderFactory(status=status)


def snapshot_on(html: str) -> str:
    return re.search(r'id="staff-alert-shown" value="([^"]*)"', html).group(1)


def state_of(user) -> AlertState:
    return AlertState.objects.get(user=user)


# --- The counts ----------------------------------------------------------------------


def test_new_orders_count_only_placed_orders():
    orders(2)
    for status in OrderStatus:
        if status != OrderStatus.PLACED:
            orders(1, status)
    assert alerts.current_counts() == AlertCounts(new_orders=2, low_stock=0)


@pytest.mark.parametrize("stock", range(0, 8))
@pytest.mark.parametrize("threshold", [0, 1, 5])
def test_low_stock_uses_the_same_rule_as_the_stock_status(stock, threshold):
    ProductFactory(stock=stock, low_stock_threshold=threshold)
    expected = stock_status(stock, threshold) != StockStatus.IN_STOCK  # out of stock counts too
    assert Product.objects.low_stock().count() == int(expected)
    assert alerts.current_counts().low_stock == int(expected)


def test_low_stock_counts_active_products_only():
    ProductFactory(stock=1, low_stock_threshold=5)
    ProductFactory(stock=0, low_stock_threshold=5)
    ProductFactory(stock=1, low_stock_threshold=5, is_active=False)
    ProductFactory(stock=9, low_stock_threshold=5)
    assert alerts.current_counts() == AlertCounts(new_orders=0, low_stock=2)


# --- What the pop-up shows ----------------------------------------------------------


def test_pop_up_shows_both_counts_with_links(staff_client, clock):
    orders(3)
    ProductFactory(stock=1, low_stock_threshold=5)
    ProductFactory(stock=0, low_stock_threshold=5)
    html = staff_client.get(HOME).content.decode()

    assert 'data-alert="visible"' in html
    assert "Needs attention:" in html
    order_link = reverse("dashboard:order_list") + "?status=placed"
    assert (
        f'<a href="{order_link}" id="alert-new-orders" class="whitespace-nowrap">3 new orders</a>'
        in html
    )
    assert '<span aria-hidden="true"> · </span><span class="sr-only">, </span>' in html
    assert (
        f'<a href="{reverse("dashboard:product_list")}" id="alert-low-stock" '
        'class="whitespace-nowrap">2 low stock</a>' in html
    )


@pytest.mark.parametrize(
    ("placed", "low", "shown", "absent"),
    [
        (1, 0, "1 new order<", "low stock"),
        (0, 1, "1 low stock", "new order"),
    ],
)
def test_pop_up_shows_only_the_counts_that_are_not_zero(
    staff_client, clock, placed, low, shown, absent
):
    orders(placed)
    for _ in range(low):
        ProductFactory(stock=1, low_stock_threshold=5)
    html = alert_html(staff_client)
    region = html.split('id="staff-alert-status"')[0]
    assert shown in region
    assert absent not in region
    assert " · " not in region


def test_nothing_to_report_shows_nothing(staff_client, clock):
    ProductFactory(stock=9, low_stock_threshold=5)
    html = staff_client.get(HOME).content.decode()
    assert "data-alert=" not in html
    assert 'id="alert-dismiss"' not in html
    # The region and its live region are still there, ready for the poll.
    assert 'id="staff-alert"' in html and 'id="staff-alert-status"' in html


def test_pop_up_is_on_every_dashboard_page_and_nowhere_else(staff_client, clock):
    orders(1)
    for name in ("home", "product_list", "order_list", "pickup", "customer_list"):
        html = staff_client.get(reverse(f"dashboard:{name}")).content.decode()
        assert html.count('id="staff-alert"') == 1, name
        assert "1 new order" in html, name
    for url in (reverse("catalog:index"), reverse("cart:detail"), reverse("orders:list")):
        assert 'id="staff-alert' not in staff_client.get(url).content.decode()


# --- Live region and keyboard ----------------------------------------------------------


def test_live_region_is_a_polite_status_outside_the_swapped_area(staff_client, clock):
    orders(3)
    ProductFactory(stock=1, low_stock_threshold=5)
    html = staff_client.get(HOME).content.decode()

    status = re.search(
        r'<div id="staff-alert-status" role="status" class="sr-only">([^<]*)</div>', html
    )
    assert status, "the live region is a persistent role=status element"
    assert status.group(1).strip() == "Needs attention: 3 new orders, 1 low stock."
    # The live region comes before, not inside, the area htmx swaps.
    assert html.index('id="staff-alert-status"') < html.index('<div id="staff-alert"')
    region = re.search(r'<div id="staff-alert"[^>]*>', html).group(0)
    assert 'role="status"' not in region and "aria-live" not in region


def test_poll_updates_the_live_region_out_of_band(staff_client, clock):
    orders(2)
    html = alert_html(staff_client)
    assert (
        '<div id="staff-alert-status" hx-swap-oob="innerHTML">Needs attention: 2 new orders.'
        in html
    )


def test_region_polls_every_30_seconds_sending_what_it_shows(staff_client, clock):
    html = staff_client.get(HOME).content.decode()
    region = re.search(r'<div id="staff-alert"[^>]*>', html, re.S).group(0)
    assert f'hx-get="{POLL}"' in region
    assert 'hx-trigger="every 30s"' in region
    assert 'hx-include="#staff-alert-shown"' in region
    assert 'hx-swap="innerHTML"' in region
    assert 'hx-disinherit="*"' in region
    # If a swap removes the focused button, focus moves to the message.
    assert "hx-on::before-swap" in region and "staff-alert-message" in region


def test_buttons_are_keyboard_operable_forms_that_work_without_javascript(staff_client, clock):
    orders(1)
    html = staff_client.get(HOME).content.decode()
    for action, button_id, label in (
        (DISMISS, "alert-dismiss", 'Dismiss<span class="sr-only"> alert</span>'),
        (SNOOZE, "alert-snooze-hour", "Snooze 1 hour"),
        (SNOOZE, "alert-snooze-day", "Snooze until end of day"),
    ):
        button = f'<button type="submit" class="btn-outline" id="{button_id}">{label}</button>'
        assert button in html
        assert (
            f'<form method="post" action="{action}" hx-post="{action}" hx-target="#staff-alert"'
            in html
        )
    assert 'id="staff-alert-message" tabindex="-1"' in html
    assert html.count('name="csrfmiddlewaretoken"') >= 3


# --- The 204 poll ---------------------------------------------------------------------


def test_unchanged_poll_gets_204_with_no_content_to_swap(staff_client, clock):
    orders(3)
    shown = snapshot_on(staff_client.get(HOME).content.decode())

    response = staff_client.get(POLL, {"shown": shown}, **HTMX)

    assert response.status_code == 204
    assert response.content == b""  # htmx swaps nothing, so nothing is announced again


@pytest.mark.parametrize("state", ["hidden", "snoozed"])
def test_unchanged_hidden_or_snoozed_pop_up_gets_204(staff_client, staff, clock, state):
    orders(1)
    if state == "hidden":
        press(staff_client, "alert-dismiss")
    else:
        alerts.snooze(staff, alerts.SnoozeLength.HOUR)
    shown = snapshot_on(alert_html(staff_client))
    assert staff_client.get(POLL, {"shown": shown}, **HTMX).status_code == 204


def test_changed_poll_gets_the_new_pop_up(staff_client, clock):
    orders(3)
    shown = snapshot_on(staff_client.get(HOME).content.decode())
    orders(1)

    response = staff_client.get(POLL, {"shown": shown}, **HTMX)

    assert response.status_code == 200
    assert "4 new orders" in response.content.decode()


@pytest.mark.parametrize("shown", ["", "rubbish", "eyJ1c2VyIjoxfQ:forged:signature"])
def test_missing_or_forged_snapshot_gets_the_full_pop_up(staff_client, clock, shown):
    orders(1)
    response = staff_client.get(POLL, {"shown": shown}, **HTMX)
    assert response.status_code == 200
    assert "1 new order" in response.content.decode()


def test_another_staff_members_snapshot_is_not_trusted(client, staff, clock):
    orders(1)
    other = StaffFactory()
    client.force_login(other)
    their_snapshot = snapshot_on(alert_html(client))
    client.force_login(staff)
    assert client.get(POLL, {"shown": their_snapshot}, **HTMX).status_code == 200


def test_poll_is_never_cached(staff_client, clock):
    response = staff_client.get(POLL, **HTMX)
    assert "no-cache" in response["Cache-Control"] and "no-store" in response["Cache-Control"]


# --- Dismiss: the signed snapshot of what was shown ----------------------------------------


def test_dismiss_records_the_counts_shown_not_a_fresh_count(staff_client, staff, clock):
    orders(3)
    page = staff_client.get(HOME).content.decode()  # shows "3 new orders"
    shown = snapshot_on(page)
    orders(1)  # arrives before the button is pressed

    staff_client.post(DISMISS, {"shown": shown, "next": HOME})

    state = state_of(staff)
    assert (state.dismissed_new_orders, state.dismissed_low_stock) == (3, 0)
    # So the 4th order, which the staff member never saw, still shows.
    html = alert_html(staff_client)
    assert is_shown(html) and "4 new orders" in html


@pytest.mark.parametrize(
    "shown",
    [
        "",
        "not-signed",
        signing.dumps({"display": "visible", "new_orders": 99, "low_stock": 99}, salt="other"),
    ],
    ids=["missing", "unsigned", "wrong-salt"],
)
def test_dismiss_refuses_a_missing_or_edited_snapshot(staff_client, staff, clock, shown):
    orders(1)
    response = staff_client.post(DISMISS, {"shown": shown, "next": HOME}, follow=True)

    assert not AlertState.objects.filter(user=staff).exists()
    assert escape(ALERT_CHANGED) in response.content.decode()
    assert is_shown(alert_html(staff_client))


def test_dismiss_refuses_an_edited_count(staff_client, staff, clock):
    orders(1)
    payload = signing.loads(snapshot_on(alert_html(staff_client)), salt=alerts.SNAPSHOT_SALT)
    token = signing.dumps({**payload, "new_orders": 99}, salt=alerts.SNAPSHOT_SALT)
    tampered = token.split(":")[0] + ":" + snapshot_on(alert_html(staff_client)).split(":")[1]

    staff_client.post(DISMISS, {"shown": tampered, "next": HOME})

    assert not AlertState.objects.filter(user=staff).exists()


def test_dismiss_refuses_another_staff_members_snapshot(client, staff, clock):
    orders(1)
    other = StaffFactory()
    client.force_login(other)
    their_snapshot = snapshot_on(alert_html(client))
    client.force_login(staff)

    client.post(DISMISS, {"shown": their_snapshot, "next": HOME})

    assert not AlertState.objects.exists()


@pytest.mark.parametrize(
    "payload",
    [
        {"display": "snoozed", "new_orders": 1, "low_stock": 0},
        {"display": "visible", "new_orders": -1, "low_stock": 0},
        {"display": "visible", "new_orders": True, "low_stock": 0},
        {"display": "visible", "new_orders": "3", "low_stock": 0},
    ],
)
def test_shown_counts_accepts_only_a_visible_pop_ups_whole_counts(staff, payload):
    token = signing.dumps({"user": staff.pk, **payload}, salt=alerts.SNAPSHOT_SALT)
    assert alerts.shown_counts(staff, token) is None


def test_dismiss_changes_no_counts_orders_or_menu(staff_client, clock):
    orders(3)
    product = ProductFactory(stock=1, low_stock_threshold=5)
    press(staff_client, "alert-dismiss")

    assert Order.objects.placed().count() == 3
    assert Product.objects.get(pk=product.pk).stock == 1
    page = staff_client.get(reverse("dashboard:order_list")).content.decode()
    assert '<span id="placed-order-count">3</span>' in page
    assert 'data-alert="visible"' not in page
    products = staff_client.get(reverse("dashboard:product_list")).content.decode()
    assert "Low Stock" in products  # the badge always shows


def test_dismissed_alert_stays_hidden_when_counts_fall(staff_client, clock):
    orders(3)
    press(staff_client, "alert-dismiss")
    Order.objects.filter(pk=Order.objects.first().pk).update(status=OrderStatus.PREPARING)
    assert not is_shown(alert_html(staff_client))


def test_dismissal_follows_counts_down_so_a_new_order_after_a_fall_shows(
    staff_client, staff, clock
):
    orders(3)
    press(staff_client, "alert-dismiss")
    first = Order.objects.order_by("pk").first()
    Order.objects.filter(pk=first.pk).update(status=OrderStatus.PREPARING)  # 2 waiting
    assert not is_shown(alert_html(staff_client))
    assert state_of(staff).dismissed_new_orders == 2

    orders(1)  # 3 waiting again, but one of them is new
    html = alert_html(staff_client)
    assert is_shown(html) and "3 new orders" in html


def test_following_counts_down_writes_nothing_when_no_count_fell(
    staff, clock, django_assert_num_queries
):
    orders(2)
    alerts.dismiss(staff, AlertCounts(new_orders=2, low_stock=0))
    with django_assert_num_queries(3):  # two counts and the state; no UPDATE
        alerts.alert_for(staff)


def test_after_15_minutes_nothing_to_report_shows_nothing(staff_client, clock):
    orders(1)
    press(staff_client, "alert-dismiss")
    Order.objects.update(status=OrderStatus.PREPARING)
    clock.advance(minutes=30)
    assert "data-alert=" not in alert_html(staff_client)


def test_dismissing_again_after_it_returns_hides_it_again(staff_client, clock):
    orders(1)
    press(staff_client, "alert-dismiss")
    clock.advance(minutes=15)
    assert is_shown(alert_html(staff_client))
    press(staff_client, "alert-dismiss")
    assert not is_shown(alert_html(staff_client))
    clock.advance(minutes=14)
    assert not is_shown(alert_html(staff_client))


# --- Snooze and resume -------------------------------------------------------------------


def test_snooze_until_end_of_day_hides_it_until_midnight_shop_time(staff_client, staff, clock):
    orders(1)
    press(staff_client, "alert-snooze-day")
    assert state_of(staff).snoozed_until == datetime(2026, 12, 2, 0, 0, tzinfo=CHICAGO)

    clock.now = datetime(2026, 12, 2, 5, 59, 59, tzinfo=UTC)  # 23:59:59 in the shop
    orders(5)
    assert not is_shown(alert_html(staff_client))
    clock.advance(seconds=1)  # midnight
    assert is_shown(alert_html(staff_client))


def test_shop_time_zone_is_america_chicago():
    assert django_settings.TIME_ZONE == "America/Chicago"
    assert alerts.shop_timezone() == ZoneInfo("America/Chicago")


@pytest.mark.parametrize(
    ("now", "midnight_utc"),
    [
        # 10:00 CST → midnight CST (UTC−6)
        (datetime(2026, 12, 1, 16, 0, tzinfo=UTC), datetime(2026, 12, 2, 6, 0, tzinfo=UTC)),
        # 23:30 CST, already 05:30 the next day in UTC
        (datetime(2026, 12, 2, 5, 30, tzinfo=UTC), datetime(2026, 12, 2, 6, 0, tzinfo=UTC)),
        # 00:00 exactly → the next midnight, a whole day away
        (datetime(2026, 12, 2, 6, 0, tzinfo=UTC), datetime(2026, 12, 3, 6, 0, tzinfo=UTC)),
        # The day the clocks go back (1 Nov 2026): midnight CST
        (datetime(2026, 11, 1, 15, 0, tzinfo=UTC), datetime(2026, 11, 2, 6, 0, tzinfo=UTC)),
        # The evening before they go back: midnight still CDT (UTC−5)
        (datetime(2026, 10, 31, 17, 0, tzinfo=UTC), datetime(2026, 11, 1, 5, 0, tzinfo=UTC)),
        # The day the clocks go forward (14 Mar 2027): midnight CDT
        (datetime(2027, 3, 14, 17, 0, tzinfo=UTC), datetime(2027, 3, 15, 5, 0, tzinfo=UTC)),
    ],
)
def test_end_of_day_is_the_next_local_midnight_even_when_clocks_change(now, midnight_utc):
    until = alerts.end_of_day(now)
    assert until == midnight_utc
    assert until.utcoffset() is not None  # aware
    local = until.astimezone(CHICAGO)
    assert (local.hour, local.minute, local.second) == (0, 0, 0)


def test_snooze_message_names_the_time(staff_client, clock):
    orders(1)
    response = staff_client.post(SNOOZE, {"length": "hour", "next": HOME}, follow=True)
    html = response.content.decode()
    assert (
        "Alerts snoozed until 11:00 AM. The Orders count and Low Stock badges still show." in html
    )
    assert 'data-alert="snoozed"' in html
    assert "Alerts snoozed until 11:00 AM." in html.split('data-alert="snoozed"')[1]


def test_snoozed_line_has_resume_even_with_nothing_to_report(staff_client, staff, clock):
    alerts.snooze(staff, alerts.SnoozeLength.DAY)
    html = staff_client.get(HOME).content.decode()
    assert "Alerts snoozed until midnight." in html
    assert (
        '<button type="submit" class="btn-outline" id="alert-resume">Resume alerts</button>' in html
    )


def test_snooze_replaces_a_dismissal(staff_client, staff, clock):
    orders(1)
    press(staff_client, "alert-dismiss")
    staff_client.post(SNOOZE, {"length": "hour", "next": HOME})
    assert state_of(staff).dismissed_at is None
    clock.advance(hours=1)
    assert is_shown(alert_html(staff_client))  # not held back by the old dismissal


def test_resume_shows_it_again_at_once(staff_client, staff, clock):
    orders(2)
    press(staff_client, "alert-snooze-day")
    assert not is_shown(alert_html(staff_client))

    response = staff_client.post(RESUME, {"next": HOME}, follow=True)

    assert "Alerts are back on." in response.content.decode()
    assert state_of(staff).snoozed_until is None
    assert is_shown(alert_html(staff_client))


def test_resume_without_a_snooze_creates_nothing(staff_client, staff, clock):
    staff_client.post(RESUME, {"next": HOME})
    assert not AlertState.objects.exists()


@pytest.mark.parametrize("length", ["", "week", "HOUR"])
def test_snooze_needs_a_known_length(staff_client, staff, clock, length):
    orders(1)
    response = staff_client.post(SNOOZE, {"length": length, "next": HOME}, follow=True)
    assert "Choose how long to snooze the alerts for." in response.content.decode()
    assert not AlertState.objects.exists()


def test_snooze_hides_even_after_a_dismissal_would_have_returned(staff_client, clock):
    orders(1)
    press(staff_client, "alert-snooze-hour")
    clock.advance(minutes=30)
    orders(3)
    assert not is_shown(alert_html(staff_client))


# --- htmx and no-JavaScript responses ---------------------------------------------------------


def test_htmx_dismiss_returns_the_hidden_pop_up_and_announces_it(staff_client, clock):
    orders(1)
    shown = snapshot_on(alert_html(staff_client))
    response = staff_client.post(DISMISS, {"shown": shown}, **HTMX)
    html = response.content.decode()

    assert response.status_code == 200
    assert 'data-alert="note"' in html and "Alert dismissed." in html
    assert re.search(
        r'<div id="staff-alert-status" hx-swap-oob="innerHTML">Alert dismissed\.', html
    )
    assert 'data-alert="visible"' not in html


def test_htmx_refused_dismiss_shows_the_error_with_the_pop_up(staff_client, clock):
    orders(1)
    response = staff_client.post(DISMISS, {"shown": "forged"}, **HTMX)
    html = response.content.decode()
    assert 'data-alert="visible"' in html
    assert (
        '<p class="field-error order-last basis-full" id="staff-alert-error">'
        f"{escape(ALERT_CHANGED)}</p>" in html
    )


def test_htmx_snooze_and_resume_swap_the_pop_up(staff_client, clock):
    orders(1)
    snoozed = staff_client.post(SNOOZE, {"length": "hour"}, **HTMX).content.decode()
    assert 'data-alert="snoozed"' in snoozed and 'id="alert-resume"' in snoozed
    resumed = staff_client.post(RESUME, **HTMX).content.decode()
    assert 'data-alert="visible"' in resumed
    assert '<div id="staff-alert-status" hx-swap-oob="innerHTML">Alerts are back on.' in resumed


def test_without_javascript_each_button_returns_to_the_same_page_with_a_message(
    staff_client, clock
):
    orders(1)
    page = reverse("dashboard:order_list") + "?status=placed"
    html = staff_client.get(page).content.decode()
    assert f'name="next" value="{page}"' in html

    response = staff_client.post(SNOOZE, {"length": "hour", "next": page})

    assert response.status_code == 302 and response["Location"] == page
    followed = staff_client.get(page).content.decode()
    assert "Alerts snoozed until" in followed


@pytest.mark.parametrize(
    "next_url",
    [
        "https://evil.example/dashboard/",
        "//evil.example/dashboard/",
        "/cart/",
        "",
        "javascript:alert(1)",
    ],
)
def test_next_is_only_ever_a_dashboard_page_on_this_site(staff_client, clock, next_url):
    response = staff_client.post(RESUME, {"next": next_url})
    assert response["Location"] == HOME


def test_htmx_forms_return_to_the_page_htmx_is_on(staff_client, clock):
    orders(1)
    page = reverse("dashboard:customer_list") + "?q=sam"
    html = staff_client.get(
        POLL, HTTP_HX_CURRENT_URL=f"http://testserver{page}", **HTMX
    ).content.decode()
    assert f'name="next" value="{page}"' in html
    outside = staff_client.get(POLL, HTTP_HX_CURRENT_URL="http://testserver/cart/", **HTMX)
    assert f'name="next" value="{HOME}"' in outside.content.decode()


def test_csrf_is_required_on_every_button(client, staff, clock):
    csrf_client = type(client)(enforce_csrf_checks=True)
    csrf_client.force_login(staff)
    for url in (DISMISS, SNOOZE, RESUME):
        assert csrf_client.post(url, {"length": "hour"}).status_code == 403
    assert not AlertState.objects.exists()


# --- Per staff member ----------------------------------------------------------------------


def test_each_staff_members_choice_is_their_own(client, staff, clock):
    orders(2)
    other = StaffFactory()
    client.force_login(staff)
    press(client, "alert-dismiss")
    assert not is_shown(alert_html(client))

    client.force_login(other)
    assert is_shown(alert_html(client))
    press(client, "alert-snooze-hour")
    assert state_of(staff).snoozed_until is None
    assert state_of(other).dismissed_at is None


def test_one_alert_state_per_staff_member_in_the_database(staff, clock):
    alerts.dismiss(staff, AlertCounts(1, 0))
    alerts.snooze(staff, alerts.SnoozeLength.HOUR)
    alerts.dismiss(staff, AlertCounts(2, 0))
    assert AlertState.objects.filter(user=staff).count() == 1
    with pytest.raises(IntegrityError), transaction.atomic():
        AlertState.objects.create(user=staff)


def test_superuser_has_the_pop_up_too(client, clock):
    orders(1)
    client.force_login(SuperuserFactory())
    assert is_shown(alert_html(client))


@pytest.mark.parametrize(
    "make_user",
    [lambda: UserFactory(), lambda: StaffFactory(is_active=False)],
    ids=["customer", "inactive-staff"],
)
def test_only_active_staff_have_alert_state(make_user):
    user = make_user()
    for call in (
        lambda: alerts.alert_for(user),
        lambda: alerts.dismiss(user, AlertCounts(1, 0)),
        lambda: alerts.snooze(user, alerts.SnoozeLength.HOUR),
        lambda: alerts.resume(user),
    ):
        with pytest.raises(PermissionDenied):
            call()
    assert not AlertState.objects.exists()


def test_alert_display_rules_in_order(staff, clock):
    now = clock()
    state = AlertState(user=staff)
    nothing, some = AlertCounts(0, 0), AlertCounts(1, 0)
    assert alerts.alert_display(nothing, None, now) == AlertDisplay.HIDDEN
    assert alerts.alert_display(some, None, now) == AlertDisplay.VISIBLE
    state.snoozed_until = now  # ended exactly now
    assert alerts.alert_display(some, state, now) == AlertDisplay.VISIBLE
