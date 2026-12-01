# Testing

Read when writing or running tests, or finishing a plan phase. Full list: [PRD › Testing Decisions](../prd/buff-shop.md#testing-decisions).

## Tools and targets
- pytest-django, factory_boy (factories for users, categories, products, carts and orders), pytest-cov, ruff.
- **85% line coverage.**
- Test behaviour through public interfaces: the Django test client for views, service functions for business rules.
- Layout: `<app>/tests/test_*.py`. Factories are in `<app>/tests/factories.py` (`accounts.tests.factories`: `UserFactory`, `StaffFactory`, `SuperuserFactory`, `DEFAULT_PASSWORD`; `catalog.tests.factories`: `CategoryFactory` (get-or-create by name, reuses the seeded categories), `ProductFactory`).
- Factories set `is_staff=False` and `is_superuser=False` explicitly on `UserFactory`, so a "customer" can never gain a role from a default.
- **Persistent dashboard access test** (`dashboard/tests/`):
  - `walk.py` discovers every route in the `dashboard` namespace or under `/dashboard/`, following nested `include()`s to any depth, and requests each one with **all eight HTTP methods**.
  - `test_access.py`: anonymous → login redirect back to the exact URL; customer → 403; plain staff → 403 on `superuser_only` routes; staff/superuser let in on their registered methods.
  - Routes needing no arguments are requested by path even if unregistered. A route that can't be built is a failure, never skipped.
  - `test_every_dashboard_route_is_walkable` fails unless every route is named, class-based, uses `StaffRequiredMixin`, and is registered in `routes.py` with sample kwargs that build it, its exact methods, and the right `superuser_only`. Stale entries fail too.
  - **Adding a dashboard route = add one `RouteSpec` to `dashboard/tests/routes.py`.** Never weaken or bypass this test.
  - `test_walk.py` tests the walk itself against `walk_fixture_urls.py` (nested files, an unguarded route, a stray route, a superuser-only route).
- `config/tests/test_admin_site.py`: `/admin/` refuses anonymous, customers and plain staff (pages, data changes and the admin login form) and works for the superuser.
- `demo/tests/test_seed_demo.py` covers idempotency, protected data and the refusal under production settings (in a subprocess).
- `config/tests/test_settings.py` checks the SQLite options and runs `check --deploy` under prod settings in a subprocess.
- The root `conftest.py` points `MEDIA_ROOT` at a temporary folder for every test, so tests that seed or upload never write to `media/`.
- **The test database is a SQLite file**, not Django's in-memory default (root `conftest.py`, `django_db_modify_db_settings`). In-memory shared-cache SQLite fails a waiting writer at once with "database table is locked", so it can't test concurrency. `PRAGMA synchronous=OFF` keeps it fast without changing locking.
- **Stock** (`stock/tests/`): `test_change_stock.py` (the TDD rules, validation, rollback when the history insert fails, tokens, append-only history); `test_concurrency.py` (real threads with their own connections, `django_db(transaction=True)`, released together by a barrier; checked to fail against a naive read-then-write helper); `test_admin.py` (view-only). The dashboard page is in `dashboard/tests/test_stock_page.py`.
- The negative-stock CHECK constraint is tested on its own in `catalog/tests/test_models.py`.
- **Products (Phase 13):** `dashboard/tests/test_product_rules.py` (the two TDD rules: bad uploads refused at the field with nothing stored; the edit form never writes stock, even when a stock change lands mid-request (it wraps `ProductUpdateView.get_object`)); `dashboard/tests/test_products.py` (the pages, opening stock, every form error, alt text, the stored copy, invalid replacements keeping the photo, removing, inactive hiding from catalog/search/cart but not past orders, links and menu, PUT refused); `catalog/tests/test_services.py` (`create_product()`/`update_product()`: zero and positive opening stock, rollback deleting the stored photo, stale stock never written, delete after commit only, outer rollback, failed save, failed delete logged, shared files); `catalog/tests/test_images.py` (the 40-megapixel boundary with real 1-bit PNGs, decompression-bomb warning and error with `Image.MAX_IMAGE_PIXELS` patched low, malformed and cut-short files, other formats, MPO, resizing, format, compression, metadata, rotation, colour profile, modes, the admin resizing too).
- A replaced photo is deleted only after commit: wrap a view or service call that replaces or removes a photo in `django_capture_on_commit_callbacks(execute=True)` to see the old file deleted. The root `conftest.py` points `MEDIA_ROOT` at `tmp_path`, so tests can list stored files.
- **Catalog search (Phase 12):** `catalog/tests/test_search.py` (partial, description, case, multi-word and wildcard matching; inactive products and the `active()` helper; the category alone, combined and unknown; sorting and pagination keeping both; the status line and empty states; the plain GET form and its htmx upgrade; the htmx partial, history restore and `Vary`). `catalog/tests/test_catalog_view.py` still covers the unfiltered catalog.
- **Cart** (`cart/tests/`, factories `CartFactory`, `CartLineFactory` (writes straight to the DB, no capping)): `test_cart_rules.py` (the two TDD rules: capped at stock, inactive dropped from the total); `test_models.py` (add/set rules, validation, never touching stock, constraints, reactivation); `test_views.py` (login required, persistence across sessions, add, no-JS and htmx paths, live region, CSRF, header count and its query cost); `test_concurrency.py` (threads, like the stock one; checked to fail against a naive `add()`).
- **Orders** (`orders/tests/`, factories `OrderFactory` (straight to the DB, no stock deducted), `OrderLineFactory`): `test_checkout_rules.py` (the three TDD rules: short items change nothing and are all named; a repeated submission makes one order; a pickup-code collision draws again); `test_place_order.py` (deductions and movements, snapshots, cart emptying, numbering and the year boundary, refusals, unique constraints); `test_concurrency.py` (threads: the last unit, simultaneous repeats, distinct numbers); `test_views.py` (login, 404 for other users' orders and QR, the cart button, confirmation, alerts, `never_cache`); `test_models.py` (codes, numbers, QR size); `test_status_rules.py` (the three Phase 7 TDD rules: the transition table over every from/to/actor combination, checked against its own copy of the PRD's list; one history row per change; cancel restores stock); `test_change_status.py` (stale copies, who may act, reasons, cancellation details, append-only history, the DB constraints, rollback); `test_history_and_cancel_views.py` (login, 404 for another user's cancel, the history page, the order page's history and cancel link, the confirmation page, repeats and races); `test_steps.py` (`next_step()` / `previous_step()` for every status and actor, always within the table); `test_ready_email_rules.py` (the two Phase 9 TDD rules: the Ready email never contains the pickup code in any form; a mail failure leaves the order Ready, logged without the code); `test_ready_email.py` (no email for every other move, a bounce sends again, nothing before commit or after a rollback or stale move, the wording and link, plain text without HTML escaping, random codes, the dev console output in readable 8-bit, failure logging). `OrderFactory(status=…)` writes a Cancelled order as cancelled by the customer, as the DB requires. The stock helper's order link is tested in `stock/tests/test_change_stock.py`.
- **Staff orders** (`dashboard/tests/`): `test_order_rules.py` (the two Phase 8 TDD rules: staff cancel needs a reason and the customer sees it; a stale advance is refused, from two staff clients); `test_orders.py` (the list, the filter and its counts, ordering and pagination, the "Orders (N)" menu count, the order page's buttons per status, advance/undo/cancel, refused and forged moves, cancel restoring stock, the customer seeing the store's reason, the status history table (Phase 9), the advance button sending the Ready email, and a mail failure showing no error page, and the seeded data). Post an action with the status the page showed: `{"status": …}`.
- **Pickup verification (Phase 10):** `dashboard/tests/test_pickup_rules.py` (the three TDD rules, plain POST and htmx: a typed code matches a Ready order with its items, quantities and total; every rejection's exact message, never showing the customer, items or total; Confirm Handover twice records one pickup and touches no stock); `dashboard/tests/test_pickup.py` (markup and accessibility hooks, menu and links, CSRF on each endpoint, the full no-JS workflow, htmx results and form errors, the order changing between preview and confirm, refused cancels/undo after pickup through the real pages, the pause as 429/200, no code in any URL or log line, `sensitive_post_parameters`); `orders/tests/test_handover.py` (the service: lookups change nothing, validation before any `orders_order` query, raw length cap, ambiguous matches fail safe, staff-only, one history row and no stock, UPDATE and history roll back together, a status change inside the confirm, after-pickup refusals, the table check); `orders/tests/test_pickup_rate_limit.py` (a controllable `timezone.now`: the limit, malformed input counting, per staff, resuming at exactly 15 minutes, paused attempts not extending it, the sliding window, expired rows deleted, the one warning); `orders/tests/test_pickup_concurrency.py` (threads: two staff confirming at once; a burst of simultaneous wrong codes can't pass the limit, checked to fail against a version without the transaction); `orders/tests/test_pickup_codes.py` (normalising, validating, the DB constraints, the migration's pre-check). `config/tests/test_error_reports.py`: exception reports mask the posted code in every frame (checked to leak with Django's default filter) and hide `DEMO_PICKUP_CODE`.
- **Accounts (Phase 11):** `accounts/tests/test_lockout_rules.py` (the two TDD rules: 5 failures lock that email only, not other emails from the same IP; the lock ends at exactly 15 minutes, tries while locked don't extend it, the countdown wording); `test_lockout.py` (the settings, unknown emails locked identically, the lock following the email across IPs, case and spaces, a success clearing the count, the lockout page, safe `next`, blank emails, nothing private in logs or stored attempts, `clear_lockout()`); `test_profile.py`; `test_password_change.py` (the four validators, this session kept and others ended); `test_password_reset.py` (same page for unknown emails, the link working once, old sessions ended, lockout cleared, the readable console email, a mail failure, `LongLinkEmail` under both policies). Seed: `demo/tests/test_seed_demo.py` (the lockout demo customer, a rerun unlocking demo accounts only).
- **django-axes in tests:** log in through the login page or `force_login()`, never `client.login()` (axes needs the request). A controllable clock must patch `axes.handlers.proxy.now` and `axes.attempts.now` as well as `django.utils.timezone.now` (see `test_lockout_rules.py`).
- In a test that checks the code isn't in a traceback, build the code at runtime: reports quote source lines too.
- `config/tests/test_htmx.py` pins the vendored htmx file's hash and version, its licence, and that pages load only the local copy and send the CSRF header.
- `dashboard/tests/walk_fixture_urls.py` includes `catalog`, `accounts`, `cart` and `orders` URLs because `base.html` links to them; add any new app the header links to.
- The test runner swaps in an in-memory mailer, so read `config.settings.dev` directly to check the dev mail config. Use `mailoutbox`/`mail.outbox` for sent mail.
- **Emails sent after commit** (the Ready email) never run inside a test's transaction on their own. Wrap the action in `django_capture_on_commit_callbacks(execute=True)`. To make the mail server fail, set `settings.MAILERS` to a backend whose `send_messages()` raises.
- Dates in pages are in the shop's local time (`America/Chicago`). Compare with `timezone.localtime(...)`, never a UTC date, or the test fails in the evening.

## Build with TDD (`/tdd`)
Each phase's TDD picks, and the tests to write first, are in the "TDD" subsection of that phase in [plans/buff-shop.md](../plans/buff-shop.md). The PRD's must-haves:
- the stock-change helper
- the status-transition table
- pickup code verification
- the dashboard access-control test

## Required critical-rule tests
- **Stock and checkout:**
  - all short items are named, with nothing deducted
  - the cart is untouched on failure
  - stock never goes negative
  - a double submit creates one order
  - cancel restores stock
  - every change writes a history row
- **Concurrency:** two simultaneous checkouts for the last unit; exactly one succeeds.
- **Pickup:** right code, wrong code, used code, cancelled order, not-yet-Ready order, and case/hyphen normalisation (`dashboard/tests/test_pickup_rules.py`).
- **Transitions:** every allowed and disallowed move; Picked Up reachable only by verification; the override is superuser-only, can't leave Cancelled, needs a reason, and is logged.
- **Access:**
  - a test walks **every** `/dashboard/` URL as both an anonymous user and a customer, and both are refused
  - `/admin/` refuses plain staff
  - another user's order gives a 404
  - staff can't disable staff or the superuser
- **Lockout** (`accounts/tests/test_lockout_rules.py`, `test_lockout.py`):
  - 5 failures cause a 15-minute lock
  - the error is generic
  - a disabled user can't log in and their sessions end

## Manual demo checklist (no Playwright)
- the 360 px layout
- QR display and laptop webcam scanning
- a keyboard-only order walkthrough
- screen-reader announcement of htmx updates
- both emails in the console
