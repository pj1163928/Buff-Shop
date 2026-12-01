"""Exception reports that never contain a pickup code.

Django's ``SafeExceptionReporterFilter`` already masks POST fields named by
``sensitive_post_parameters`` and variables named by ``sensitive_variables``,
but only in the decorated function's own frame. A code passed further down
(for example into ``QuerySet.filter(pickup_code=…)``) would still show in the
local variables of a debug page or an error email. This filter also masks,
in every frame, any value that contains the code posted with the request, in
any of its forms, and hides settings such as ``DEMO_PICKUP_CODE``.

Used for every exception report through ``DEFAULT_EXCEPTION_REPORTER_FILTER``.
"""

import re

from django.utils.regex_helper import _lazy_re_compile
from django.views.debug import SafeExceptionReporterFilter

from orders.codes import format_pickup_code, normalize_pickup_code

# The POST field that carries a pickup code (the dashboard pickup forms).
PICKUP_CODE_FIELD = "code"


class PickupCodeSafeExceptionReporterFilter(SafeExceptionReporterFilter):
    hidden_settings = _lazy_re_compile(
        "API|TOKEN|KEY|SECRET|PASS|SIGNATURE|HTTP_COOKIE|PICKUP_CODE", flags=re.I
    )

    def _posted_code_forms(self, request) -> list[str]:
        """The posted code as typed, normalised and displayed (lower case), if it is sensitive."""
        if request is None or PICKUP_CODE_FIELD not in getattr(
            request, "sensitive_post_parameters", []
        ):
            return []
        typed = request.POST.get(PICKUP_CODE_FIELD, "").strip()
        code = normalize_pickup_code(typed)
        forms = {typed, code, format_pickup_code(code)} if code else set()
        # Very short input can't identify an order and would mask everything.
        return [form.lower() for form in forms if len(form) >= 4]

    def get_traceback_frame_variables(self, request, tb_frame):
        variables = super().get_traceback_frame_variables(request, tb_frame)
        forms = self._posted_code_forms(request)
        if not forms:
            return variables
        cleansed = []
        for name, value in variables:
            text = repr(value).lower()
            if any(form in text for form in forms):
                value = self.cleansed_substitute
            cleansed.append((name, value))
        return cleansed
