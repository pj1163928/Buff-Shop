"""Exception reports (debug pages and error emails) never contain a pickup code."""

import sys

import pytest
from django.test import RequestFactory
from django.views.debug import ExceptionReporter, get_default_exception_reporter_filter

from config.error_reports import PickupCodeSafeExceptionReporterFilter

FORMS = ("k7f29q", "k7f-29q")


def pickup_request(typed="k7f-29q"):
    request = RequestFactory().post("/dashboard/pickup/", {"code": typed})
    request.sensitive_post_parameters = ("code",)  # as the pickup views set it
    return request


def report_for(request) -> tuple[str, str]:
    """A report of an error raised deep below the view, where Django's own
    ``sensitive_variables`` doesn't reach (like ``QuerySet.filter(pickup_code=…)``)."""

    def deep_in_the_orm(**kwargs):
        lookup = kwargs  # noqa: F841 - a local holding the code, as in Django's frames
        raise RuntimeError("database went away")

    # Built at runtime, like the real code: the report quotes source lines too.
    code = request.POST.get("code", "").replace("-", "").strip().upper()
    try:
        deep_in_the_orm(pickup_code=code, other="harm" + "less")
    except RuntimeError:
        reporter = ExceptionReporter(request, *sys.exc_info())
    return reporter.get_traceback_text(), reporter.get_traceback_html()


def test_the_project_uses_the_pickup_code_filter():
    assert isinstance(
        get_default_exception_reporter_filter(), PickupCodeSafeExceptionReporterFilter
    )


@pytest.mark.parametrize("typed", ["k7f-29q", "K7F29Q", " K7F-29Q "])
def test_the_posted_code_is_masked_in_every_frame_and_the_post_data(typed):
    text, html = report_for(pickup_request(typed))

    for report in (text, html):
        lowered = report.lower()
        for form in FORMS:
            assert form not in lowered
        assert "harmless" not in lowered  # the whole variable holding the code is masked
    assert "********************" in text and "********************" in html


def test_a_request_without_a_sensitive_code_is_reported_normally():
    request = RequestFactory().post("/accounts/profile/", {"first_name": "Sam"})
    _, html = report_for(request)
    assert "harmless" in html  # nothing to hide: local variables (HTML report) shown as usual


def test_the_demo_pickup_code_setting_is_hidden(settings):
    settings.DEMO_PICKUP_CODE = "K7F29Q"
    request = RequestFactory().post("/", {"code": "x"})
    text, html = report_for(request)
    assert "DEMO_PICKUP_CODE" in text
    assert "K7F29Q" not in text.split("DEMO_PICKUP_CODE", 1)[1][:80]


def test_very_short_input_does_not_mask_everything():
    _, html = report_for(pickup_request("k7"))
    assert "harmless" in html
