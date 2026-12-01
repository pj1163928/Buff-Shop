"""The alert state on real SQLite, from separate threads and connections (Phase 15).

Like the other concurrency tests: each thread has its own connection and a
barrier releases them together, so this checks what the database does when
one staff member's tabs (or double clicks) arrive at the same moment.
"""

import pytest

from accounts.tests.factories import StaffFactory
from dashboard import alerts
from dashboard.alerts import AlertCounts
from dashboard.models import AlertState
from orders.tests.factories import OrderFactory
from orders.tests.test_pickup_concurrency import race

pytestmark = pytest.mark.django_db(transaction=True)


def ok(call):
    def run() -> str:
        call()
        return "ok"

    return run


def test_simultaneous_first_presses_make_one_row_and_no_error():
    staff = StaffFactory()

    outcomes = race(
        [
            ok(lambda: alerts.dismiss(staff, AlertCounts(3, 1))),
            ok(lambda: alerts.dismiss(staff, AlertCounts(3, 1))),
            ok(lambda: alerts.snooze(staff, alerts.SnoozeLength.HOUR)),
            ok(lambda: alerts.dismiss(staff, AlertCounts(3, 1))),
        ]
    )

    assert outcomes == ["ok"] * 4
    assert AlertState.objects.filter(user=staff).count() == 1


def test_simultaneous_polls_and_a_dismiss_never_raise_the_dismissed_counts():
    staff = StaffFactory()
    for _ in range(2):
        OrderFactory()
    alerts.dismiss(staff, AlertCounts(5, 0))  # shown 5, now only 2 waiting

    outcomes = race(
        [ok(lambda: alerts.alert_for(staff)) for _ in range(3)]
        + [ok(lambda: alerts.dismiss(staff, AlertCounts(2, 0)))]
    )

    assert outcomes == ["ok"] * 4
    state = AlertState.objects.get(user=staff)
    assert state.dismissed_new_orders == 2
