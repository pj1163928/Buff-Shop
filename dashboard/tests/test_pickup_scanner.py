"""The pickup page's camera scanner (Phase 15).

The camera itself runs in the browser and is checked by hand (no browser
automation in this project). These tests check what the server controls:
the scanner loads only on the pickup page, its markup, that it can only feed
the existing form (so every scanned code goes through ``check_pickup_code()``),
and that the script handles every camera outcome. The library itself is
pinned in ``config/tests/test_vendored_scanner.py``.
"""

import re

import pytest
from django.conf import settings
from django.urls import reverse

from accounts.tests.factories import StaffFactory, UserFactory
from dashboard.tests.routes import DASHBOARD_ROUTES
from orders.models import OrderStatus
from orders.qr import qr_png
from orders.tests.factories import OrderFactory, OrderLineFactory

pytestmark = pytest.mark.django_db

PICKUP = reverse("dashboard:pickup")
SCRIPT = (settings.BASE_DIR / "static" / "js" / "pickup-scanner.js").read_text(encoding="utf-8")
# The script without its comments, for checks about what it does.
CODE = re.sub(r"/\*.*?\*/|//[^\n]*", "", SCRIPT, flags=re.S)
HTMX = "/static/vendor/htmx/htmx-2.0.11.min.js"
ZXING = "/static/vendor/zxing/zxing-browser-0.2.1.min.js"
SCANNER = "/static/js/pickup-scanner.js"


@pytest.fixture
def staff_client(client):
    client.force_login(StaffFactory(is_superuser=False))
    return client


def scripts(html: str) -> list[str]:
    return re.findall(r'<script[^>]*src="([^"]+)"', html)


# --- Loaded only on the pickup page --------------------------------------------------


def test_pickup_page_loads_the_scanner_after_htmx(staff_client):
    html = staff_client.get(PICKUP).content.decode()
    assert scripts(html) == [HTMX, ZXING, SCANNER]
    # Deferred, so they run in this order after the page is parsed.
    assert re.search(rf'<script src="{ZXING}" integrity="sha384-[^"]+" defer>', html)
    assert f'<script src="{SCANNER}" defer></script>' in html


def test_no_other_page_loads_the_scanner(staff_client):
    pages = [
        reverse(name)
        for name, spec in DASHBOARD_ROUTES.items()
        if "GET" in spec.methods
        and not spec.kwargs
        and name not in {"dashboard:pickup", "dashboard:alerts"}
    ]
    pages += [reverse("catalog:index"), reverse("cart:detail"), reverse("orders:list")]
    for url in pages:
        html = staff_client.get(url).content.decode()
        assert scripts(html) == [HTMX], url


def test_the_pickup_result_partial_loads_no_script(staff_client):
    response = staff_client.post(PICKUP, {"code": "K7F29Q"}, HTTP_HX_REQUEST="true")
    assert "<script" not in response.content.decode()


# --- Markup --------------------------------------------------------------------------


def test_scanner_card_is_hidden_until_javascript_shows_it(staff_client):
    html = staff_client.get(PICKUP).content.decode()
    card = re.search(r'<section class="card h-fit" id="scanner"[^>]*>', html).group(0)
    assert card.endswith(" hidden>")
    assert 'aria-labelledby="scanner-heading"' in card
    assert '<h2 id="scanner-heading"' in html and "Scan with camera" in html


def test_typed_form_comes_first_and_is_never_hidden(staff_client):
    html = staff_client.get(PICKUP).content.decode()
    assert html.index('id="pickup-form"') < html.index('id="scanner"')
    form = re.search(r'<form method="post" action="[^"]+" id="pickup-form"[^>]*>', html).group(0)
    assert "hidden" not in form
    assert '<label for="id_code"' in html


def test_scanner_controls_are_keyboard_buttons_with_a_status_line(staff_client):
    html = staff_client.get(PICKUP).content.decode()
    assert re.search(
        r'<button type="button" class="[^"]*" id="scanner-start">.*Start camera</button>', html
    )
    assert re.search(
        r'<button type="button" class="[^"]*" id="scanner-stop" hidden>.*Stop camera</button>', html
    )
    assert '<p id="scanner-status" role="status"' in html
    video = re.search(r"<video[^>]*>", html).group(0)
    assert 'aria-label="Camera preview"' in video
    assert "muted" in video and "playsinline" in video and "hidden" in video


# --- A scan feeds the existing form, never anything else ------------------------------


def test_script_only_fills_and_submits_the_existing_form():
    assert 'getElementById("pickup-form")' in SCRIPT
    assert 'getElementById("id_code")' in SCRIPT
    assert "form.requestSubmit()" in SCRIPT
    # No request of its own: no URL, fetch, XHR or htmx call.
    for forbidden in ("fetch(", "XMLHttpRequest", "htmx.ajax", "/dashboard/", "http"):
        assert forbidden not in CODE, forbidden


def test_script_asks_for_the_camera_only_from_the_start_button():
    # decodeFromConstraints (which asks for permission) is called only in start(),
    # and start() is called only by the Start camera button.
    assert SCRIPT.count("decodeFromConstraints(") == 1
    start = SCRIPT.index("function start()")
    assert SCRIPT.index("decodeFromConstraints(") > start
    assert re.findall(r"\bstart\b(?!\()", SCRIPT.split("function start()")[1]) == ["start"]
    assert 'startButton.addEventListener("click", start)' in SCRIPT


def test_script_ignores_repeated_reads_until_the_check_finishes():
    on_scan = SCRIPT.split("function onScan(result) {")[1].split("\n  }\n")[0]
    # The guard comes before anything else, and the flag is set before submitting.
    assert on_scan.strip().startswith("if (!result || checking || !controls) return;")
    assert on_scan.index("checking = true") < on_scan.index("form.requestSubmit()")
    assert on_scan.index("stopCamera()") < on_scan.index("form.requestSubmit()")
    # Start can't run again while a scanned code is being checked...
    assert "if (controls || starting || checking) return;" in SCRIPT
    # ...until the form's own request has finished.
    after = SCRIPT.split('"htmx:afterRequest"')[1]
    assert "event.detail.elt !== form" in after and "checking = false" in after


def test_script_releases_the_camera_on_stop_and_when_leaving():
    assert "controls.stop()" in SCRIPT
    assert 'stopButton.addEventListener("click"' in SCRIPT
    pagehide = SCRIPT.split('"pagehide"')[1].split("});")[0]
    assert "stopCamera()" in pagehide
    # A camera that starts after the page was left is stopped at once.
    assert "if (leaving) {\n          stopCamera();" in SCRIPT


@pytest.mark.parametrize(
    ("outcome", "errors"),
    [
        ("denied", ["NotAllowedError", "SecurityError"]),
        ("noCamera", ["NotFoundError", "OverconstrainedError"]),
        ("busy", ["NotReadableError"]),
    ],
)
def test_script_explains_each_camera_failure_and_points_to_the_typed_field(outcome, errors):
    for error in errors:
        assert f'case "{error}":' in SCRIPT
    message = re.search(rf"\n    {outcome}:(.*?),\n    (?:\w+:|}})", SCRIPT, re.S).group(1)
    assert "TYPE_INSTEAD" in message
    assert 'var TYPE_INSTEAD = " Type the code in the Pickup code box instead.";' in SCRIPT


def test_script_explains_an_insecure_page_before_asking():
    assert "window.isSecureContext === false" in SCRIPT
    assert "secure page (HTTPS) or at localhost" in SCRIPT
    insecure = SCRIPT.index("window.isSecureContext === false")
    assert insecure < SCRIPT.index("new window.ZXingBrowser.BrowserQRCodeReader")


# --- What a QR code holds is checked like a typed code ----------------------------------


@pytest.fixture
def scanned_text():
    """What the customer's QR code holds: the code as shown, e.g. ``K7F-29Q``."""

    def text(order) -> str:
        assert qr_png(order.pickup_code_display)  # the order page's QR encodes exactly this
        return order.pickup_code_display

    return text


def test_a_scanned_code_for_a_ready_order_shows_the_preview(staff_client, scanned_text):
    order = OrderFactory(status=OrderStatus.READY, user=UserFactory(first_name="Sam"))
    OrderLineFactory(order=order)
    response = staff_client.post(PICKUP, {"code": scanned_text(order)}, HTTP_HX_REQUEST="true")
    html = response.content.decode()
    assert 'id="pickup-preview"' in html and order.order_number in html


@pytest.mark.parametrize("status", [OrderStatus.PLACED, OrderStatus.PREPARING])
def test_scanning_cannot_skip_the_ready_check(staff_client, scanned_text, status):
    order = OrderFactory(status=status)
    response = staff_client.post(PICKUP, {"code": scanned_text(order)}, HTTP_HX_REQUEST="true")
    html = response.content.decode()
    assert 'data-outcome="not_ready"' in html
    assert 'id="pickup-preview"' not in html and "Confirm Handover" not in html
