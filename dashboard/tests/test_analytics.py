"""Analytics (Phase 16): periods, figures and the staff page.

The two TDD rules (revenue split, best-sellers without cancelled orders) are
in ``test_analytics_rules.py``.
"""

from datetime import datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest
from django.urls import reverse
from django.utils import timezone

from accounts.models import User
from accounts.tests.factories import StaffFactory, UserFactory
from catalog.models import Product
from catalog.tests.factories import ProductFactory
from dashboard.alerts import current_counts
from dashboard.analytics import (
    BEST_SELLER_LIMIT,
    DateRange,
    Period,
    analytics_for,
    parse_period,
    period_range,
)
from orders.models import Order, OrderLine, OrderStatus
from orders.tests.factories import OrderFactory, OrderLineFactory

pytestmark = pytest.mark.django_db

CHICAGO = ZoneInfo("America/Chicago")
URL = reverse("dashboard:analytics")
SHOPPER = "shopper@buffs.wtamu.edu"


def local(*args) -> datetime:
    """A moment in shop time (America/Chicago)."""
    return datetime(*args, tzinfo=CHICAGO)


def customer():
    """One customer for every order in a test (making a user hashes a password: slow)."""
    return User.objects.filter(email=SHOPPER).first() or UserFactory(email=SHOPPER)


def order_at(
    placed_at, *, status=OrderStatus.PICKED_UP, product=None, price="10.00", qty=1, user=None
):
    """An order placed at ``placed_at`` with one line."""
    order = OrderFactory(status=status, placed_at=placed_at, user=user or customer())
    OrderLineFactory(
        order=order,
        product=product or ProductFactory(),
        unit_price=Decimal(price),
        quantity=qty,
    )
    return order


@pytest.fixture
def staff_client(client):
    client.force_login(StaffFactory(is_superuser=False))
    return client


# --- Periods ----------------------------------------------------------------------


def test_parse_period_falls_back_to_all_time():
    assert parse_period("week") == Period.WEEK
    assert parse_period("month") == Period.MONTH
    assert parse_period("all") == Period.ALL
    for unknown in (None, "", "year", "WEEK", "week "):
        assert parse_period(unknown) == Period.ALL


def test_this_week_runs_monday_to_monday_in_shop_time():
    # Wednesday 2 December 2026, 10:00 in Chicago.
    week = period_range(Period.WEEK, local(2026, 12, 2, 10))
    assert week == DateRange(local(2026, 11, 30), local(2026, 12, 7))
    assert week.start.tzinfo is not None and week.end.tzinfo is not None
    assert (week.first_day.isoformat(), week.last_day.isoformat()) == ("2026-11-30", "2026-12-06")
    # Monday at 00:00 starts a new week; Sunday 23:59:59 is still the old one.
    assert period_range(Period.WEEK, local(2026, 11, 30)) == week
    assert period_range(Period.WEEK, local(2026, 12, 6, 23, 59, 59)) == week
    assert period_range(Period.WEEK, local(2026, 11, 29, 23, 59, 59)).end == week.start


def test_this_month_runs_from_the_first_to_the_next_first():
    month = period_range(Period.MONTH, local(2026, 12, 1))
    assert month == DateRange(local(2026, 12, 1), local(2027, 1, 1))
    assert period_range(Period.MONTH, local(2026, 12, 31, 23, 59, 59)) == month
    assert month.last_day.isoformat() == "2026-12-31"
    february = period_range(Period.MONTH, local(2028, 2, 29, 12))  # a leap year
    assert february == DateRange(local(2028, 2, 1), local(2028, 3, 1))


def test_all_time_has_no_range():
    assert period_range(Period.ALL, local(2026, 12, 2)) is None


def test_periods_follow_shop_time_not_utc():
    # 23:30 on Sunday in Chicago is already Monday in UTC: still the old week.
    sunday_night = local(2026, 11, 29, 23, 30)
    assert sunday_night.astimezone(ZoneInfo("UTC")).weekday() == 0
    assert period_range(Period.WEEK, sunday_night).start == local(2026, 11, 23)
    # 20:00 on 30 November in Chicago is 1 December in UTC: still November.
    assert period_range(Period.MONTH, local(2026, 11, 30, 20)).start == local(2026, 11, 1)


def test_periods_cross_clock_changes_at_local_midnight():
    # Clocks go back on Sunday 1 November 2026: the week starts in CDT and ends in CST.
    week = period_range(Period.WEEK, local(2026, 11, 1, 12))
    assert week == DateRange(local(2026, 10, 26), local(2026, 11, 2))
    assert week.start.utcoffset() == timedelta(hours=-5)
    assert week.end.utcoffset() == timedelta(hours=-6)
    # Clocks go forward on 8 March 2026: March starts in CST and ends in CDT.
    march = period_range(Period.MONTH, local(2026, 3, 15))
    assert march.start.utcoffset() == timedelta(hours=-6)
    assert march.end.utcoffset() == timedelta(hours=-5)
    utc = ZoneInfo("UTC")
    assert march.end.astimezone(utc) - march.start.astimezone(utc) == timedelta(days=31, hours=-1)


@pytest.mark.parametrize("period", [Period.WEEK, Period.MONTH])
def test_figures_change_exactly_at_the_period_boundaries(period):
    now = local(2026, 12, 9, 15)  # Wednesday 9 December
    placed = period_range(period, now)
    second = timedelta(seconds=1)
    just_before = order_at(placed.start - second, price="1.00")
    at_start = order_at(placed.start, price="20.00", status=OrderStatus.PLACED)
    just_before_end = order_at(placed.end - second, price="300.00")
    at_end = order_at(placed.end, price="4000.00")

    report = analytics_for(period, now)

    # start <= placed_at < end: the start counts, the end belongs to the next period.
    assert report.revenue.collected == Decimal("300.00")
    assert report.revenue.pending == Decimal("20.00")
    assert report.total_orders == 2
    sold = {row.product for row in report.best_sellers}
    assert sold == {at_start.lines.get().product, just_before_end.lines.get().product}
    assert just_before.lines.get().product not in sold
    assert at_end.lines.get().product not in sold
    # All time counts every one of them.
    everything = analytics_for(Period.ALL, now)
    assert everything.revenue.collected == Decimal("4301.00")
    assert everything.total_orders == 4


def test_week_and_month_differ_when_their_starts_differ():
    now = local(2026, 12, 1, 9)  # Tuesday 1 December: the week began on 30 November
    order_at(local(2026, 11, 30, 12), price="5.00")  # this week, last month
    order_at(local(2026, 12, 1, 8), price="7.00")  # both
    order_at(local(2026, 10, 15), price="11.00")  # neither

    assert analytics_for(Period.WEEK, now).revenue.collected == Decimal("12.00")
    assert analytics_for(Period.MONTH, now).revenue.collected == Decimal("7.00")
    assert analytics_for(Period.ALL, now).revenue.collected == Decimal("23.00")


# --- Figures ----------------------------------------------------------------------


def test_status_counts_list_every_status_with_cancelled_in_the_total():
    for status, how_many in [
        (OrderStatus.PLACED, 3),
        (OrderStatus.READY, 1),
        (OrderStatus.CANCELLED, 2),
    ]:
        for _ in range(how_many):
            OrderFactory(status=status, user=customer())

    report = analytics_for(Period.ALL)

    assert [(row.status, row.count) for row in report.status_counts] == [
        (OrderStatus.PLACED, 3),
        (OrderStatus.PREPARING, 0),
        (OrderStatus.READY, 1),
        (OrderStatus.PICKED_UP, 0),
        (OrderStatus.CANCELLED, 2),
    ]
    assert report.total_orders == 6


def test_an_empty_shop_shows_zeros():
    report = analytics_for(Period.ALL)
    assert report.revenue.collected == Decimal("0.00")
    assert report.revenue.pending == Decimal("0.00")
    assert report.total_orders == 0
    assert all(row.count == 0 for row in report.status_counts)
    assert report.best_sellers == []


def test_revenue_counts_whole_cents_over_many_lines():
    # 1,000 lines of 3 × 0.10 plus one large line: a floating-point sum drifts here.
    category = ProductFactory().category
    products = Product.objects.bulk_create(
        Product(title=f"Pencil {n}", category=category, price=Decimal("0.10")) for n in range(1000)
    )
    orders = [OrderFactory(status=OrderStatus.PICKED_UP, user=customer()) for _ in range(2)]
    OrderLine.objects.bulk_create(
        OrderLine(
            order=orders[n % 2],
            product=product,
            product_name=product.title,
            unit_price=Decimal("0.10"),
            quantity=3,
        )
        for n, product in enumerate(products)
    )
    order_at(timezone.now(), price="99999.99", qty=7)

    assert analytics_for(Period.ALL).revenue.collected == Decimal("700299.93")


def test_best_sellers_are_at_most_five_ranked_by_units_then_name():
    def sold(title, units, status=OrderStatus.PLACED):
        product = Product.objects.filter(title=title).first() or ProductFactory(title=title)
        order_at(timezone.now(), product=product, qty=units, status=status)
        return product

    sold("Gamma", 4)
    sold("Alpha", 4)
    sold("Beta", 4)
    sold("Delta", 9, OrderStatus.PICKED_UP)
    sold("Epsilon", 1, OrderStatus.READY)
    sold("Epsilon", 1, OrderStatus.PREPARING)
    sold("Zeta", 1)
    sold("Eta", 1)

    best = analytics_for(Period.ALL).best_sellers

    assert len(best) == BEST_SELLER_LIMIT == 5
    assert [(row.rank, row.product.title, row.units) for row in best] == [
        (1, "Delta", 9),
        (2, "Alpha", 4),
        (3, "Beta", 4),
        (4, "Gamma", 4),
        (5, "Epsilon", 2),
    ]


def test_best_seller_ties_use_the_current_name_not_the_saved_one():
    renamed = ProductFactory(title="Zebra mug")
    other = ProductFactory(title="Middle mug")
    order_at(timezone.now(), product=renamed, qty=2)  # saved as "Zebra mug"
    order_at(timezone.now(), product=other, qty=2)
    Product.objects.filter(pk=renamed.pk).update(title="Aardvark mug")

    best = analytics_for(Period.ALL).best_sellers

    assert [row.product.title for row in best] == ["Aardvark mug", "Middle mug"]


def test_best_sellers_include_inactive_products():
    retired = ProductFactory(title="Old hoodie", is_active=False)
    order_at(timezone.now(), product=retired, qty=3)

    [row] = analytics_for(Period.ALL).best_sellers

    assert row.product == retired and row.units == 3


def test_low_stock_lists_active_products_at_or_below_their_threshold():
    ProductFactory(title="Plenty", stock=6, low_stock_threshold=5)
    at_threshold = ProductFactory(title="At threshold", stock=5, low_stock_threshold=5)
    empty = ProductFactory(title="Empty", stock=0, low_stock_threshold=5)
    own_threshold = ProductFactory(title="Warns early", stock=7, low_stock_threshold=8)
    ProductFactory(title="Inactive and low", stock=1, is_active=False)
    ProductFactory(title="Never warns", stock=1, low_stock_threshold=0)

    low = analytics_for(Period.ALL).low_stock

    assert low == [empty, at_threshold, own_threshold]
    # The same products the alert pop-up counts.
    assert len(low) == current_counts().low_stock


def test_low_stock_ignores_the_period():
    ProductFactory(stock=0)
    for period in Period:
        assert len(analytics_for(period).low_stock) == 1


# --- The page ---------------------------------------------------------------------


def test_page_shows_every_figure_as_text(staff_client):
    hoodie = ProductFactory(title="Buff Hoodie", stock=50)
    retired = ProductFactory(title="Old Cap", is_active=False, stock=50)
    low = ProductFactory(title="Goggles", stock=2, low_stock_threshold=5)
    order_at(timezone.now(), product=hoodie, price="19.99", qty=3)
    order_at(timezone.now(), product=retired, price="5.00", qty=1, status=OrderStatus.READY)
    order_at(timezone.now(), product=hoodie, price="19.99", qty=8, status=OrderStatus.CANCELLED)

    response = staff_client.get(URL)

    assert response.status_code == 200
    html = response.content.decode()
    assert "<h1" in html and "Analytics</h1>" in html
    assert "$59.97" in html  # Collected
    assert "$5.00" in html  # Pending
    assert '<strong id="total-orders">3</strong> orders in total.' in html
    for label in ("Placed", "Preparing", "Ready for Pick Up", "Picked Up", "Cancelled"):
        assert f'<th scope="row" class="px-4 py-3 font-normal">{label}</th>' in html
    assert "Buff Hoodie</a>" in html and "Old Cap</a>" in html
    assert "<span>Inactive</span>" in html  # the retired best-seller, in words
    assert "Goggles</th>" in html and "<span>Low Stock: 2 left</span>" in html
    assert reverse("dashboard:product_stock", args=[low.pk]) in html


def test_page_defaults_to_all_time_and_marks_the_chosen_period(staff_client):
    for query, label in [
        ("", "All time"),
        ("?period=nonsense", "All time"),
        ("?period=week", "This week"),
        ("?period=month", "This month"),
    ]:
        html = staff_client.get(URL + query).content.decode()
        filters = html.split('id="period-filters"')[1].split("</ul>")[0]
        assert filters.count('aria-current="page"') == 1, query
        assert f'aria-current="page">{label}</a>' in filters, query
        assert f'Showing <strong class="text-charcoal">{label}</strong>' in html


def test_period_links_keep_all_time_at_the_plain_url(staff_client):
    html = staff_client.get(URL).content.decode()
    assert f'href="{URL}" class="dash-link border border-line"' in html
    assert f'href="{URL}?period=week"' in html
    assert f'href="{URL}?period=month"' in html


def test_page_says_which_dates_a_period_covers(staff_client):
    placed = period_range(Period.WEEK)
    html = staff_client.get(URL + "?period=week").content.decode()
    assert f'<time datetime="{placed.first_day.isoformat()}">' in html
    assert f'<time datetime="{placed.last_day.isoformat()}">' in html
    assert "(shop time)" in html
    assert "every order ever placed." in staff_client.get(URL).content.decode()


def test_page_period_filter_changes_the_figures(staff_client):
    product = ProductFactory(title="Old seller")
    order_at(timezone.now() - timedelta(days=45), product=product, price="40.00")
    order_at(timezone.now(), price="2.50")

    all_time = staff_client.get(URL).content.decode()
    week = staff_client.get(URL + "?period=week").content.decode()

    assert "$42.50" in all_time and "Old seller</a>" in all_time
    assert "$2.50" in week and "$42.50" not in week and "Old seller" not in week


def test_page_empty_states(staff_client):
    html = staff_client.get(URL).content.decode()
    assert "No sales in this period." in html
    assert "No active product is at or below its low-stock threshold." in html
    assert "$0.00" in html


def test_menu_and_home_link_to_analytics(staff_client):
    html = staff_client.get(reverse("dashboard:home")).content.decode()
    assert html.count(f'href="{URL}"') == 2  # the menu and the home card
    assert 'aria-current="page"' not in html.split(f'href="{URL}"')[1].split(">")[0]


def test_page_query_count_does_not_grow_with_best_sellers(
    staff_client, django_assert_max_num_queries
):
    for index in range(5):
        order_at(timezone.now(), product=ProductFactory(stock=0), qty=index + 1)
    staff_client.get(URL)  # warm up session and the like
    with django_assert_max_num_queries(12):
        staff_client.get(URL)


def test_page_refuses_post(staff_client):
    assert staff_client.post(URL).status_code == 405


def test_orders_on_the_page_come_from_every_customer():
    # Staff analytics aren't scoped to a user: every customer's orders count.
    order_at(timezone.now(), price="1.00")
    order_at(timezone.now(), price="2.00", user=UserFactory())
    assert Order.objects.values("user").distinct().count() == 2
    assert analytics_for(Period.ALL).revenue.collected == Decimal("3.00")
