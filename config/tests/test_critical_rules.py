"""Every critical rule in the PRD has a test, whatever the coverage number (Phase 18).

Coverage only says which lines ran, not which rules were checked. This list
matches each critical rule from the PRD's Testing Decisions to the tests that
prove it, and fails if any of them is deleted or renamed. The tests themselves
run as part of the normal suite; this file only makes sure they are still there.

When you rename one of these tests, update its entry here too.
"""

import importlib

import pytest

CRITICAL_RULES: dict[str, list[str]] = {
    # --- Checkout and stock ---------------------------------------------------------
    "deduction succeeds when stock is sufficient": [
        "orders.tests.test_place_order::"
        "test_successful_checkout_deducts_stock_with_one_checkout_movement_per_line",
    ],
    "every short item is named and nothing is deducted; the cart is untouched": [
        "orders.tests.test_checkout_rules::test_checkout_with_short_items_changes_nothing",
    ],
    "stock never goes negative": [
        "stock.tests.test_change_stock::test_stock_change_refused_when_result_would_be_negative",
        "catalog.tests.test_models::test_database_rejects_negative_stock_written_directly",
    ],
    "a double submit creates one order": [
        "orders.tests.test_checkout_rules::test_repeated_submission_creates_one_order",
    ],
    "cancel restores stock": [
        "orders.tests.test_status_rules::test_customer_cancel_restores_stock",
        "dashboard.tests.test_order_rules::test_staff_cancel_requires_reason",
    ],
    "every stock change writes a history row": [
        "stock.tests.test_change_stock::test_stock_change_records_history",
    ],
    "stock adjustments need a reason": [
        "stock.tests.test_change_stock::test_requests_that_break_the_rules_are_refused",
    ],
    # --- Concurrency ---------------------------------------------------------------
    "two simultaneous checkouts for the last unit: exactly one succeeds": [
        "orders.tests.test_concurrency::"
        "test_two_simultaneous_checkouts_for_the_last_unit_only_one_succeeds",
        "stock.tests.test_concurrency::"
        "test_two_simultaneous_deductions_of_the_last_unit_only_one_succeeds",
    ],
    # --- Pickup code ---------------------------------------------------------------
    "the correct code on a Ready order succeeds, normalised for case and hyphen": [
        "dashboard.tests.test_pickup_rules::test_typed_code_matches_ready_order",
    ],
    "wrong, used, cancelled and not-yet-Ready codes are rejected with the right message": [
        "dashboard.tests.test_pickup_rules::test_code_rejection_messages",
    ],
    "handover is recorded once": [
        "dashboard.tests.test_pickup_rules::test_confirm_handover_twice_records_one_pickup",
    ],
    # --- Status transitions --------------------------------------------------------
    "every allowed move succeeds, every other is refused, Picked Up only by verification": [
        "orders.tests.test_status_rules::test_transition_table",
    ],
    "every status change writes one history row": [
        "orders.tests.test_status_rules::test_status_change_writes_history",
    ],
    "a stale status change is refused": [
        "dashboard.tests.test_order_rules::test_stale_status_change_is_refused",
    ],
    "the override is superuser-only, needs a reason and is logged": [
        "dashboard.tests.test_override_rules::test_override_requires_superuser_and_reason",
    ],
    "the override can't leave Cancelled": [
        "dashboard.tests.test_override_rules::test_override_cannot_leave_cancelled",
    ],
    "an override into Cancelled restores stock once": [
        "dashboard.tests.test_override_rules::test_override_into_cancelled_restores_stock_once",
    ],
    # --- Access control ------------------------------------------------------------
    "every /dashboard/ URL refuses anonymous users and customers": [
        "dashboard.tests.test_access::test_dashboard_routes_redirect_anonymous_to_login",
        "dashboard.tests.test_access::test_dashboard_routes_forbid_customers",
        "dashboard.tests.test_access::test_every_dashboard_route_is_walkable",
        "dashboard.tests.test_access::test_superuser_only_routes_forbid_plain_staff",
    ],
    "the built-in admin refuses plain staff": [
        "config.tests.test_admin_site::test_customers_and_plain_staff_are_refused_every_admin_page",
    ],
    "customers get 'not found' for other users' orders": [
        "orders.tests.test_views::test_another_users_order_and_its_qr_are_not_found",
    ],
    "staff can't disable themselves, other staff or the superuser": [
        "dashboard.tests.test_customer_rules::test_staff_cannot_disable_protected_accounts",
    ],
    # --- Lockout and disabling -----------------------------------------------------
    "5 failures lock that email (and only that email) for 15 minutes": [
        "accounts.tests.test_lockout_rules::test_five_failures_lock_that_email_only",
        "accounts.tests.test_lockout_rules::test_lockout_expires_after_15_minutes",
    ],
    "the login error doesn't reveal whether the email exists": [
        "accounts.tests.test_login::"
        "test_failed_login_error_is_identical_for_unknown_email_and_wrong_password",
        "accounts.tests.test_lockout::test_an_unknown_email_is_locked_exactly_like_a_real_one",
    ],
    "a disabled user can't log in and their sessions are ended": [
        "dashboard.tests.test_customer_rules::test_disabling_ends_sessions_and_blocks_login",
    ],
}

ALL_TESTS = sorted({test for tests in CRITICAL_RULES.values() for test in tests})


@pytest.mark.parametrize("test_id", ALL_TESTS)
def test_critical_rule_test_exists(test_id):
    module_name, function_name = test_id.split("::")
    module = importlib.import_module(module_name)
    function = getattr(module, function_name, None)
    assert callable(function), f"{test_id} is missing: a critical rule has lost its test"
    assert function_name.startswith("test_"), f"{test_id} wouldn't be collected by pytest"


def test_every_critical_rule_has_at_least_one_test():
    assert all(CRITICAL_RULES.values())
