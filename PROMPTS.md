# PROMPTS.md — AI Usage Log

This file is the record of AI use on this codebase. At the end of every
agent session, direct the agent to write the session log with this prompt:

> Append a session log to PROMPTS.md at the repo root, under today's date,
> newest entry at the top. Record every prompt I gave you this session, in
> order, including any corrections. End the entry with a short summary:
> the outcome, any places where I deviated from a recommended answer or
> asked follow-up questions, and anything that went sideways.

Two rules:

- Entries are added only by that prompt, never unprompted.
- New entries go at the top. Never rewrite or delete an old entry — the
  log is part of your work, and an honest log of a session that went
  sideways is worth more than a tidy one.

Each entry has this shape:

    ## YYYY-MM-DD — <one-line summary>

    ### Prompts
    1. ...

    ### Summary
    - **Outcome:** what was built and what was kept
    - **Deviations:** recommendations overridden, follow-up questions asked
    - **Sideways:** failures, wrong turns, and how they were caught
## 2026-12-01 — Low-stock counts on analytics, wider dashboard tables, alert banner layout, Visibility checkbox

### Prompts

1. "Ok for the low stock section can you make it actually show how many items
   are in stock instead of just saying low stock. Also append this to
   PROMPTS.md"
2. (Sent while the first change was being tested, with three screenshots: a
   staff order page, the Products table, the alert banner.) "Ok the orders
   menu and the products menu could also use some resizing to make sure they
   fit all of the text and make all of the menus display properly without
   looking strange. Also you can update the needs attention baner to have
   better button placement."
3. (With a screenshot of the product form's Visibility section, its label
   squeezed into a narrow column right of the card.) "please fix this in the
   visibility section"
4. "yes add it to PROMPTS.md"

### Summary

- **Outcome:** The Analytics "Low stock" badge now says how many are left
  ("Low Stock: 3 left"). Staff tables fit on a laptop screen without
  scrolling sideways, and the alert banner keeps its message and buttons
  tidy at every width. Checked in a browser at 390, 1024, 1280 and 1440 px:
  the Products table fits at 1024 px and up, and on a phone it still scrolls
  sideways, as the page says. 1438 tests pass; `ruff check` and
  `ruff format --check` clean; `static/css/site.css` rebuilt.
- **Changes:**
  - `templates/dashboard/_product_badges.html`: an optional `show_count`
    puts the units left in the Low Stock badge. Only the analytics list
    turns it on; the Products page already has a Stock column.
  - `templates/base.html`: dashboard pages use a 90rem column instead of
    72rem (header, main and footer, so they stay lined up). Shop pages are
    unchanged.
  - `templates/dashboard/base.html`: the dashboard menu is a row of links
    above the page below 1280 px, and a narrower side column (12rem, was
    14rem) from 1280 px.
  - Products, Orders and both order detail pages (staff and customer):
    product names get a minimum width so they don't break onto 3 to 4
    lines; headers such as "Price each" and "Line total", plus category
    and customer names, no longer wrap.
  - `templates/dashboard/_alert.html`: the message and the button group sit
    side by side when they fit, and otherwise the whole group drops below
    the message, so a single button never wraps on its own. "2 new orders"
    and "7 low stock" never break mid-link, and an error line spans the
    full width under both.
  - Tests: `test_analytics.py` checks "Low Stock: 2 left"; two
    `test_alerts.py` tests updated for the new classes in the exact markup
    they compare.
  - `docs/frontend.md`: the dashboard width and menu breakpoints.
  - `templates/includes/field.html`: the checkbox row gets `clear-both`.
    Each form card's `<legend>` is floated full width, and a flex row is
    placed beside a float instead of under it, which squeezed the "Active"
    label into a narrow column right of the card. Every checkbox that uses
    the shared field template is fixed. Checked in a browser at 390 and
    1280 px; the 345 catalog, product form and account tests pass.
- **Deviations:** "Show how many items are in stock" was read as the
  number inside the badge. The analytics table already had a Stock column,
  but it sat to the right of the badge and could be scrolled out of view.
  For the "menus", the fix went past the tables: at 1024 px the side
  menu still pushed Edit and Manage stock out of view, so it now becomes a
  top row up to 1280 px.
- **Sideways:** Two alert tests failed after the banner change because
  they compare exact HTML; they were updated, not the behaviour. The
  screenshot run first used the wrong Playwright version for the installed
  browser, then ran on a copy of the database, so the real one was not
  touched. `pkill -f` stopped the screenshot server but also ended its own
  shell (exit 144). The user's own dev server was left running.

## 2026-12-01 — Buff Shop: Phase 18/18, Finish and polish

### Prompts

1. The `/implement` skill, given `buff-shop[ phase 18`.
2. "yes, go ahead with 1–4" (approving the critical-rules test, the demo
   checklist, the docs and README update, and the plan ticks).

### Summary

- **Outcome:** Phase 18 built. Most of it was confirming what earlier
  phases already deliver: `seed_demo` makes orders in all five statuses,
  runs twice cleanly on a throwaway database (11 orders the first time,
  nothing new the second) and refuses production settings;
  `check --deploy --fail-level WARNING` passes under production settings
  (one deliberate silenced check, `axes.W006`); line coverage is 99%
  against the 85% floor. An automated accessibility audit of every page as
  each role found one real bug, now fixed. Each PRD critical rule is now tied
  to its tests by a guard test, and the manual checks are written up as a
  checklist with a results column. 1438 tests pass (99% line coverage);
  `ruff check` and `ruff format --check` clean.
- **Changes:**
  - `dashboard/forms.py` — `OverrideForm` uses `auto_id="id_override_%s"`,
    so its reason field no longer shares `id="id_reason"` (and its help and
    error ids) with the staff cancel form on the same page. Posted field
    names are unchanged.
  - `dashboard/tests/test_override.py` — a test that no id repeats on an
    open order's page for the superuser, before and after a form error, and
    that each label points at its own box.
  - `config/tests/test_critical_rules.py` — new: each critical rule from
    the PRD's Testing Decisions mapped to the tests that prove it; fails if
    any is deleted or renamed.
  - `docs/demo-checklist.md` — new: the manual checklist (360 px and
    1920 px, QR display and webcam scan, keyboard only, screen reader, both
    console emails, the timed first order), each with a results column.
  - `README.md` — status line (all phases built), the seed's contents, the
    demo accounts (Riley, the pickup code), more browser steps, coverage and
    the checklist link.
  - `CLAUDE.md` — current state and next step; the checklist added to the
    docs table.
  - `docs/testing.md` — the coverage floor (and why there's no
    `fail_under`), the critical-rules test, the id test, the checklist link.
  - `plans/buff-shop.md` — seed, coverage and `check --deploy` ticked.
- **TDD:** skipped, as the plan recommends: the phase adds no new
  behaviour. The id bug still got a test first, which failed (duplicate
  `id_reason` and `id_reason_helptext` on Placed, Preparing and Ready
  orders) before the fix and passed after it.
- **Decisions:** no `fail_under` coverage setting, because pytest-cov would
  then fail every run of a single test file; the number is confirmed and
  recorded instead. The manual checklist and the timed walkthrough stay
  unticked until the user runs them, since they need a real browser, webcam
  and screen reader; Phase 15's webcam check is folded into the same
  checklist. No seed changes were needed. The checklist names demo orders
  by customer and status, not number, because order numbers carry the year.
  The seed check and the audit used a throwaway database and media folder,
  so the user's `db.sqlite3` wasn't touched.
- **Deviations:** none. The id fix was applied while gathering context,
  before the brief; the brief said so and offered to undo it.
- **Sideways:** the audit script's button check first had an operator
  precedence slip and was corrected before its results were used. The new
  id test's first version guessed the textarea's attribute order wrong; it
  was checked against the real markup and corrected. The critical-rules
  test was checked by renaming one entry: it failed as it should.

## 2026-12-01 — Buff Shop: Phase 17/18, Superuser override and staff management

### Prompts

1. The `/implement` skill, given `buff-shop phase 17`.
2. "Approved, go ahead with your recommendation also include the following:"
   followed by a pasted list:
   1. Transaction safety: make the override atomic; lock the order with
      `select_for_update()` inside a transaction; status change, history
      and stock restore all succeed or all roll back, so simultaneous
      overrides can't restore stock twice; send Ready emails through
      `transaction.on_commit()`.
   2. Protect pickup verification records: when overriding out of Picked
      Up, keep the original pickup record, its time and staff member;
      invalidate the used pickup credentials; require fresh credentials if
      the order can be collected again; never rewrite history.
   3. Protect internal override reasons: keep the internal reason apart
      from the customer-facing cancellation message; the customer gets a
      standard message unless a customer-facing one is given.
   4. Staff management security, at both the service and view levels:
      active superusers only; no removing your own or another superuser's
      rights; removal keeps the account, orders and staff history; existing
      customer accounts can't be overwritten; POST and CSRF for every
      change; structured audit logs (acting superuser, account, action,
      time), no audit table needed.
3. "Approved, go ahead with the concurrency test instead, move to next red
   test" (TDD cycle 1 test approved, and the concurrency test accepted in
   place of `select_for_update()`).
4. "Approved, go ahead with the rest of the phase" (TDD cycles 1–3 accepted).

### Summary

- **Outcome:** Phase 17 built. The superuser can override an order's status
  from its staff page through the transition table: any status except out of
  Cancelled and never into Picked Up, with a required staff-only reason,
  logged as an override, restoring stock once into Cancelled, and giving the
  order a new pickup code when it leaves Picked Up for an open status. The
  superuser has `/dashboard/staff/` to add staff accounts and remove staff
  rights, with structured `accounts.staff` log lines. `seed_demo` adds an
  11th order that the owner overrides from Picked Up to Cancelled.
  1402 tests pass (99% line coverage); `ruff check` and
  `ruff format --check` clean. `seed_demo` was run twice on a throwaway
  database: 11 orders and one override on the first run, nothing new on
  the second.
- **Changes:**
  - `orders/transitions.py` — `Actor.OVERRIDE`; the table is built from the
    normal moves plus the override rows (from Placed, Preparing, Ready or
    Picked Up to any other of Placed, Preparing, Ready or Cancelled).
  - `orders/services.py` — `change_status()` takes `Actor.OVERRIDE` (active
    superuser only, reason required) and `customer_message` (only with an
    override into Cancelled; the internal reason never reaches the
    customer); draws a new pickup code inside the transaction when an order
    leaves Picked Up for an open status; `_apply_status_change()` marks the
    history row `is_override`.
  - `accounts/services.py` — `create_staff()`, `remove_staff()`,
    `EmailInUse`, `NotStaff`, `StaffAction`, and the after-commit structured
    log line (ids only).
  - `dashboard/forms.py` — `OverrideForm`, `StaffCreateForm`.
  - `dashboard/views.py`, `dashboard/urls.py`, `dashboard/tests/routes.py` —
    `OrderOverrideView`, `StaffListView`, `StaffCreateView`,
    `StaffRemoveView` (all `SuperuserRequiredMixin`), `override_targets()`,
    and the override form in `staff_order_context()`; four superuser-only
    routes registered with the access test.
  - `templates/dashboard/order_detail.html` — the "Override status" panel
    (superuser only) and the "Override" label in the history.
  - `templates/dashboard/staff_list.html`, `staff_form.html`,
    `staff_remove.html` — new; `base.html` and `home.html` — the "Staff"
    link for the superuser only.
  - `demo/seed.py` — `Actor.OVERRIDE` demo moves, `OVERRIDE_CANCEL` and
    Alex's 11th order, skipped if there's no active demo superuser.
  - Tests: `dashboard/tests/test_override_rules.py` (TDD),
    `orders/tests/test_override.py`, `orders/tests/test_override_concurrency.py`,
    `dashboard/tests/test_override.py`, `accounts/tests/test_staff_management.py`,
    `dashboard/tests/test_staff.py`; updated `orders/tests/test_status_rules.py`,
    `test_change_status.py`, `test_ready_email.py`,
    `dashboard/tests/test_orders.py` (seed counts) and
    `demo/tests/test_seed_demo.py`.
  - `static/css/site.css` — rebuilt.
  - Docs: `docs/business-rules.md` (new "Superuser override" section, staff
    accounts), `docs/architecture.md` (URLs, functions, views),
    `docs/testing.md`, `docs/workflow.md` (the seed), `CLAUDE.md` (state,
    next step); plan criteria ticked.
- **TDD:** the plan's three behaviours. (1) superuser only and reason
  required, one history row marked as an override: a real RED, made GREEN
  by the table rows, the superuser check, the reason check and
  `is_override`. (2) nothing leaves Cancelled and (3) into Cancelled
  restores stock once: both passed on their first run, because cycle 1's
  table and Phase 7's cancel path already covered them. Each was checked by
  deliberately breaking the code (letting the override leave Cancelled;
  skipping the stock restore; dropping the conditional UPDATE): the tests
  failed every time, and the code was restored.
- **Decisions:** the override can't move an order into Picked Up, keeping
  CLAUDE.md's rule that only pickup verification reaches it (approved). The
  override goes through the transition table as its own actor. A
  cancel override from Picked Up keeps the old code, which is refused as
  "Cancelled"; any other move out of Picked Up gets a new code. Staff pages
  only add *new* accounts; restoring rights to an existing account is done
  in `/admin/`. Removing staff rights doesn't end sessions: the role is read
  on every request, so the next request is refused. Audit log lines carry
  ids only (no email), matching the existing logging rule.
- **Deviations:** the pasted list asked for `select_for_update()`. It wasn't
  added: SQLite ignores it and CLAUDE.md forbids relying on it. The
  existing IMMEDIATE transaction and conditional UPDATE do the job, and the
  user accepted a concurrency test (four simultaneous override cancels
  restore stock once) in its place.
- **Sideways:** adding a new actor made 25 older tests fail, because they
  loop over every allowed move with a staff user and no reason. They were
  repaired by passing a superuser for overrides and adding the override
  rows to the table test's own copy of the agreed moves. The access walk
  caught that `FormView` also accepts PUT on the add-staff page, so it was
  limited to GET and POST. Two loose assertions in the staff service tests
  were tightened after review. The first full run had one failure: the
  staff order list test still expected the seed's old counts ("All (10)",
  "Cancelled (2)"), which had been missed when the seed tests were updated.
  It was updated to 11 and 3, and the suite was run again.

## 2026-12-01 — Buff Shop: Phase 16/18, Analytics

### Prompts

1. The `/implement` skill, given `buff-shop phase 16`.
2. "approved, go ahead with the realistic seed option and these additions:"
   followed by a pasted list:
   1. Revenue: keep the groupings (Collected = Picked Up; Pending = Placed,
      Preparing, Ready; Cancelled excluded); use saved order-line prices and
      quantities, never current product prices; `Decimal` throughout, not
      floating point; cancelled orders in neither figure.
   2. Best-sellers: rank by units, not revenue; exclude cancelled orders;
      include inactive products with sales, labelled Inactive; ties by
      current product name; at most five.
   3. Dates: Monday 00:00 week start, the 1st at 00:00 month start,
      America/Chicago, All time as the default and for unknown periods; and
      timezone-aware, half-open intervals `start <= placed_at < next_period_start`.
   4. Demo data: the realistic seeding approach, keeping stock movements,
      order placement and status history in time order; order totals
      consistent with saved prices; deterministic reruns; no change to
      existing customer stock or order states; document that a fresh
      database is needed to see the expanded demo data.
3. "approved, make it pass and move to next red test" (TDD cycle 1 approved).
4. "approved, make it pass and continue" (TDD cycle 2 approved).

### Summary

- **Outcome:** Phase 16 built: `/dashboard/analytics/` for staff, with
  Collected and Pending revenue, the order count by status, the top 5
  best-sellers, the low-stock list, and This week / This month / All time.
  `seed_demo` now places 10 demo orders spread over about six weeks.
  1242 tests pass (99% line coverage); `ruff check` and
  `ruff format --check` clean. `seed_demo` was run twice on a throwaway
  database: the first run placed orders on 20 Oct, 30 Nov and 1 Dec (This
  week Collected $143.21, This month $0.00, All time $414.66); the second
  created nothing.
- **Changes:**
  - `dashboard/analytics.py` — new: `Period`, `parse_period()`,
    `period_range()` → half-open `DateRange` in shop time, `orders_in()`,
    `revenue()` (Python `Decimal` sum of saved line prices), `status_counts()`,
    `best_sellers()`, `low_stock_products()`, `analytics_for()`.
  - `dashboard/views.py`, `dashboard/urls.py`, `dashboard/tests/routes.py` —
    `AnalyticsView` (GET only) at `dashboard:analytics`, registered with the
    access test.
  - `templates/dashboard/analytics.html` — new page: period links with
    `aria-current`, the dates covered, revenue cards, tables for statuses,
    best-sellers and low stock, empty states.
  - `templates/dashboard/base.html`, `templates/dashboard/home.html`,
    `templates/icons/chart-column.svg` — "Analytics" in the dashboard menu and
    on the home page, with a Font Awesome icon.
  - `demo/seed.py` — `PlacedWhen` and `demo_order_time()` (weeks ago, inside
    exactly one of this week / this month, now), `demo_clock()` so backdated
    orders, moves and cancels are recorded at their past times through the
    real services, `DEMO_ORDERS` reordered oldest first with 3 new Picked Up
    orders (2 for Alex, 1 for Sam), demo accounts joined 90 days back, new
    products' stock history 60 days back, and the guard that places an order
    at the real time if later history already exists.
  - `demo/management/commands/seed_demo.py` — one line pointing to the
    analytics page.
  - `static/css/site.css` — rebuilt for the new classes.
  - Tests: `dashboard/tests/test_analytics_rules.py` (TDD),
    `dashboard/tests/test_analytics.py`, and `demo/tests/test_seed_demo.py`
    (five tests updated for the new order list, seven added), and
    `dashboard/tests/test_orders.py` (the seeded filter counts).
  - Docs: `docs/architecture.md`, `docs/business-rules.md`,
    `docs/testing.md`, `docs/workflow.md`, `CLAUDE.md`; the plan's criteria
    ticked.
- **TDD:** two behaviours, as the plan recommended. (1) Revenue splits into
  Collected and Pending from saved prices, cancelled in neither, with prices
  such as 0.10 and 0.20 that only add up exactly in `Decimal`, and every
  product's price changed afterwards. (2) Best-sellers ignore cancelled
  orders (5 cancelled units don't lift product A above B). Each went RED on
  an assertion against a stub, was approved, then GREEN. Period boundaries,
  ties, the limit of 5 and the page got ordinary tests.
- **Decisions:** analytics is a module in the dashboard app, like the
  alerts; no new models or migrations. Revenue is added up in Python because
  SQLite sums decimals as floating point; units use SQL `SUM` (whole
  numbers). Best-sellers show the product's current title and link to its
  stock page. The low-stock list ignores the period, sorted out of stock
  first. Period links are plain links (no htmx needed); All time keeps the
  plain URL. The page names the dates a period covers. The seed's three
  time slots are worked out from the run's day, so the periods always differ
  except on a Monday the 1st, when week and month are the same period;
  orders in one slot are 4 hours apart and their moves 1 hour apart, and a
  test checks they fit the 12 hours the middle slot guarantees.
- **Deviations:** the user chose the recommended realistic seed and added
  the requirements in prompt 2: all were built. The brief said 3 Picked Up
  orders; there are 4 (Alex has two), which the brief's counting missed.
  The user's half-open interval was already the design and is now tested
  one second either side of each boundary.
- **Sideways:** the first regression run passed the 2-minute foreground
  limit and finished in the background. Two new tests failed for test-side
  reasons: Python subtracts two times in the same zone by wall clock, so the
  clock-change test now converts to UTC (the seed's own midpoint does the
  same); and the page has a third `aria-current` link, so the test now looks
  only inside the period links. `test_analytics.py` first took 4 minutes
  because every order made a new customer (password hashing) and a test
  made 1,000 of them; one shared customer and bulk inserts brought it to
  8 seconds. In the seed, orders sharing a slot got the same timestamp, so
  the "never before existing history" guard placed the second one at the
  real time; spacing them apart fixed it, and the new slot test keeps it
  fixed. The first full run had one failure: `dashboard/tests/test_orders.py`
  (`test_seeded_demo_data_fills_every_filter`) also pinned the old seed's
  counts, now "All (10)" and "Picked Up (4)". That run also reported 49%
  coverage for `demo/seed.py`, an artifact of editing the file's docstring
  while the run was going (the line numbers shifted); the final run measured
  it again. While checking that, a `git stash` / `git stash pop` was run by
  mistake; the working tree was checked straight after and nothing was lost.
  The README's status line still says Phases 1–3; it predates this phase and
  was left alone.

## 2026-12-01 — Buff Shop: Phase 15/18, Staff operations: camera scanner and alert pop-up

### Prompts

1. The `/implement` skill, given `buff-shop phase 15`.
2. "yes, go ahead with the Resume alerts button also include the following:"
   followed by a pasted list of required additions:
   1. Camera scanner: keep permission only after Start camera, the camera
      stopping on Stop or navigation, a scan filling the existing field and
      submitting the existing form, every scanned code going through
      `check_pickup_code()`, and camera failures never blocking typed pickup.
      Also prevent duplicate submissions from repeated detections by pausing
      scanning until the submission completes, and verify that the bundled
      library and both licences are in the repository, with a hash test on
      the exact committed file.
   2. Alert state: one `AlertState` per staff account with a database
      uniqueness constraint; state isolated per staff member; updates safe
      when two dashboard requests arrive at once; timezone-aware timestamps
      and `zoneinfo` America/Chicago for end of day; a snooze winning over
      rising counts until it expires; dismissing never affecting the real
      counts or "Orders (N)". The dismissed counts must be the counts
      actually displayed, not a fresh count, and the displayed-count snapshot
      should be signed so it can't be casually manipulated.
   3. Accessibility: the in-flow design and no-JavaScript support approved.
      Also: no repeated announcement of unchanged information; dismiss,
      snooze and resume keyboard accessible; appropriate live-region
      semantics; a test that the 204 response leaves the existing content
      untouched; the alert buttons working without htmx or JavaScript.
3. "Looks good make it pass and move to next red phase" (TDD cycle 1 approved).
4. "Looks good move to next red phase" (TDD cycle 2 approved).
5. "Looks good make it pass and move to next red test" (TDD cycle 3 approved).

### Summary

- **Outcome:** Phase 15 built. A camera QR scanner on `/dashboard/pickup/`
  that only fills and submits the existing typed-code form, and a per-staff
  alert pop-up on every dashboard page ("Needs attention: 3 new orders · 2
  low stock") polled every 30 s, with Dismiss, Snooze 1 hour, Snooze until
  end of day and Resume alerts. 1204 tests pass (99% line
  coverage); `ruff check` and
  `ruff format --check` clean. `seed_demo` was run twice on a throwaway
  database: idempotent.
- **Changes:**
  - `dashboard/models.py`, `dashboard/migrations/0001_alert_state.py` —
    `AlertState`, the dashboard app's first model: one row per staff member
    (unique one-to-one), snoozed until, dismissed at, and the dismissed counts.
  - `dashboard/alerts.py` — the alert rules: `current_counts()`,
    `alert_display()` (snooze, nothing to report, dismissal with rise or
    15 minutes), `alert_for()` with `follow_counts_down()`, `dismiss()`,
    `snooze()`, `resume()`, `end_of_day()` with `zoneinfo`, and the signed
    snapshot helpers.
  - `catalog/models.py` — `ProductQuerySet.low_stock()`, the same rule as
    `stock_status()`, for the alert count (and Phase 16).
  - `dashboard/views.py`, `dashboard/urls.py`, `dashboard/tests/routes.py` —
    the poll (204 when unchanged, `never_cache`) and the dismiss, snooze and
    resume actions (htmx partial or redirect to a safe dashboard `next`),
    registered with the access test.
  - `dashboard/templatetags/dashboard_alerts.py`,
    `templates/dashboard/_alert_region.html`, `_alert.html`,
    `_alert_status.html`, `_alert_update.html`, `templates/dashboard/base.html`
    — the in-flow pop-up on every dashboard page, with a persistent
    `role="status"` sentence updated out of band.
  - `static/vendor/zxing/` — `@zxing/browser` 0.2.1 (its npm tarball's hash
    checked) with its MIT licence and the bundled `@zxing/library`'s Apache-2.0
    licence.
  - `static/js/pickup-scanner.js`, `templates/dashboard/pickup.html`,
    `templates/base.html` — the scanner card (hidden without JavaScript), the
    script, and a `scripts` block so only the pickup page loads them.
  - `templates/icons/` — Font Awesome `bell`, `bell-slash`, `camera`,
    `video-slash`.
  - `demo/seed.py`, `demo/management/commands/seed_demo.py` — every run clears
    the demo staff account's alert state, and says so.
  - `static/css/site.css` — rebuilt for the new classes.
  - Tests: `dashboard/tests/test_alert_rules.py` (TDD),
    `test_alerts.py`, `test_alert_concurrency.py`, `test_pickup_scanner.py`,
    `config/tests/test_vendored_scanner.py`, and two seed tests.
  - Docs: `docs/architecture.md` (stack, URLs, the alerts module, research
    findings), `docs/business-rules.md`, `docs/frontend.md`,
    `docs/testing.md`, `docs/workflow.md`, `CLAUDE.md`; the plan's criteria
    ticked.
- **TDD:** three alert behaviours, each through the real pages with a
  controllable clock: a dismissed alert returns as soon as either count rises
  (orders or low stock); it returns at exactly 15:00 after a dismissal if the
  condition still holds (hidden at 14:59); a snooze hides it even when counts
  rise until it ends (hidden at 59:59, shown at 60:00), with "Orders (N)"
  right throughout. Each went RED on an assertion, was approved, then GREEN.
  The camera scanner skipped TDD: it runs in the browser and the project has
  no browser automation, so it is covered by markup and script tests plus a
  manual check.
- **Decisions:** `@zxing/browser` 0.2.1 chosen over unmaintained
  `html5-qrcode`, `qr-scanner` and `jsQR`, and over `barcode-detector`
  (needs a CDN-fetched WebAssembly file by default). The pop-up sits in the
  page flow, not floating (WCAG 2.2 2.4.11). It works without JavaScript. An
  unchanged poll gets 204. Dismiss uses the signed snapshot's counts. The
  dismissed counts follow real counts down, so a new order after one was
  prepared still shows. End of day is midnight America/Chicago, and a
  snooze clears any dismissal. The pop-up hides when both counts are 0.
  Every seed run clears the demo staff account's alert state. The announced
  sentence is a separate `role="status"` element updated out of band, so the
  buttons aren't read aloud. After a scan the camera stops (not just pauses)
  and Start stays disabled until the check answers; every decoded QR text
  is submitted unchanged, so the server alone decides what is valid. Start
  uses `aria-disabled`, not `disabled`, so keyboard focus isn't lost.
- **Deviations:** the user approved the recommended "Resume alerts" button
  and added the safeguards listed in prompt 2: a signed snapshot, the 204
  test, the duplicate-scan pause, the asset hash test and both licences,
  concurrency safety and `zoneinfo`. All were built.
  The criterion "Manual check: QR scan from a phone screen to the laptop
  webcam, and the denied-permission path" is left unticked for the user to
  do in a browser.
- **Sideways:** new tests first failed for test-side reasons, not code
  faults: an apostrophe in the refused-dismiss message is HTML-escaped in the
  page; the scanner script's header comment mentions `/dashboard/`, so the
  "no URLs in the script" check now strips comments first; and two multi-line
  messages were cut short by a one-line regex. Ruff flagged long lines and
  import order in the new tests, which were fixed. The first dashboard test run
  ran past the 2-minute foreground limit and finished in the background.

## 2026-12-01 — Buff Shop: Phase 14/18, Disable and enable customers

### Prompts

1. The `/implement` skill, given `buff-shop phase 14`.
2. "Looks good just include the following:" followed by a pasted list of
   required additions:
   1. the account change and its AccountStatusChange record must succeed or
      fail together, in a database transaction, so a failed audit write never
      leaves an account disabled without a record;
   2. with the checkbox ticked, disabling, the audit row, order cancels, stock
      restores and order history must be consistent, and a failed cancel must
      roll back the whole operation;
   3. audit records append-only, protected foreign keys so deleting a staff
      member or customer can't erase history, and strictly read-only in
      Django admin;
   4. session invalidation checked: `is_active=False` blocks later requests,
      explicit deletion works with the configured session backend, and an
      existing session can't regain access from another browser.
3. "approved, make it pass and move to next red test" (cycle 1's test
   approved).
4. "approved, move to the next red test" (cycle 2's test approved).
5. "approved, finish the remaining tests and docs" (cycle 3's test approved).

### Summary

- **Outcome:** staff manage customer accounts under `/dashboard/customers/`:
  a list (customers only, search by name or email, "Active"/"Disabled" in
  words, open-order counts), a customer page (open orders, the 10 newest
  orders, the account history), and disable and enable pages, each with a
  required reason. Disabling sets `is_active = False`, deletes every session
  the customer has, and leaves open orders alone unless staff tick "Also
  cancel these open orders", which cancels each one through the normal staff
  cancel with the disable reason. The account change, the audit row, any
  cancels (with their stock and order history) and the session deletion are
  one transaction. Staff can't disable themselves, other staff or the
  superuser (404 on the pages, `ProtectedAccount` in the service). The seed
  adds Riley Park, a disabled customer with one history row. 1081 tests pass
  (987 before; 94 new), 99% coverage. `ruff check` and `ruff format --check`
  are clean. All 6 acceptance criteria are ticked. Not committed when this
  entry was written.
- **Changes:**
  - `accounts/models.py`: `AccountStatusChange` (user and `changed_by` both
    PROTECT, action, reason, time), append-only like stock and order history,
    with DB constraints against a blank reason and a change to your own
    account; `AccountAction`, `MAX_ACCOUNT_REASON_LENGTH`;
    `User.objects.customers()`. Migration `0002_account_status_change`.
  - `accounts/services.py` (new): `disable_customer()` and
    `enable_customer()`: a conditional UPDATE (customers only, not the actor,
    not already in that state), the audit row, the optional cancels and the
    session deletion in one `transaction.atomic()`; `ProtectedAccount`,
    `AccountUnchanged`, `AccountChangeRefused`, `DisabledAccount`.
  - `accounts/sessions.py` (new): `end_sessions()` decodes each live session
    and deletes the user's through the configured engine's `SessionStore`, so
    `cached_db` clears its cache too. `accounts/checks.py` (new,
    `accounts.E001`) refuses a session engine that isn't database-backed;
    `accounts/apps.py` registers it.
  - `accounts/admin.py`: the account history, view-only (no add, change,
    delete or bulk delete).
  - `orders/models.py`: `OPEN_STATUSES` and `Order.objects.open()`.
  - `dashboard/views.py`, `forms.py`, `urls.py`: `CustomerListView`,
    `CustomerDetailView`, `CustomerStatusView` with `CustomerDisableView` /
    `CustomerEnableView`, `customer_or_404()`; `AccountReasonForm`,
    `DisableCustomerForm`; four named routes. `dashboard/tests/routes.py`
    registers them.
  - Templates: `dashboard/customer_list.html`, `customer_detail.html`,
    `customer_status_form.html`, `_account_status.html`,
    `_customer_orders.html`; a "Customers" menu link in
    `dashboard/base.html`. `static/css/site.css` rebuilt.
  - `demo/seed.py` and `seed_demo`: Riley (`riley@buffshop.test`) disabled by
    the demo staff account through `disable_customer()`. A rerun now restores
    each demo customer's status through the services, so the history records
    it, instead of setting `is_active = True` directly.
  - Tests: `dashboard/tests/test_customer_rules.py` (the 3 TDD rules),
    `dashboard/tests/test_customers.py`,
    `accounts/tests/test_account_status.py`, additions to
    `accounts/tests/test_admin.py`, `orders/tests/test_models.py` and
    `demo/tests/test_seed_demo.py`.
  - Docs: `docs/architecture.md`, `business-rules.md`, `testing.md`,
    `workflow.md`, `CLAUDE.md` (current state, next step Phase 15), the
    plan's Phase 14 criteria ticked.
- **TDD:** three behaviours, one test each: staff can't disable themselves,
  other staff or the superuser (RED on a 302 from an unscoped scaffold, then
  GREEN with the customers-only lookup plus the service check); disabling
  ends sessions and blocks login; open orders are cancelled only when ticked.
  The last two passed when first run, because the service had been written
  before them; each was then shown RED by temporarily breaking the service
  (removing the session deletion; always-cancel and never-cancel), and both
  were approved on that basis.
- **Decisions:** "disabled" is Django's `is_active`; staff, the superuser and
  yourself are 404 on the customer pages; a ticked box cancels every order
  still open when the disable is saved, and the message names each one; the
  reason is required and at most 200 characters (the cancel-reason limit);
  the list has a small name/email search (offered in the brief, not
  declined); session deletion runs inside the transaction so it rolls back
  with everything else.
- **Deviations:** the user approved the plan and added four requirements
  (atomicity of the account change and audit row, whole-operation rollback
  when a cancel fails, protected append-only history read-only in admin,
  session invalidation across backends). All four were built and each has
  tests.
- **Sideways:** the session-ending and ticked-box TDD tests didn't start RED,
  because the service was written ahead of them; this was said up front and
  covered by mutation checks. Three test mistakes were caught by running
  them: a chained `is` comparison, and flash messages that stacked up because
  redirects weren't followed. The seed's status line read "restored" even on
  a fresh database and was reworded. The seed was checked twice against a
  scratch database, so the real `db.sqlite3` wasn't touched.

## 2026-12-01 — Buff Shop: Phase 13/18, Staff product add and edit

### Prompts

1. The `/implement` skill, given `buff-shop phase 13`.
2. "Looks good just make these changes:" followed by a pasted list of required
   changes:
   1. image replacement must be transaction-safe (process before the
      transaction, delete the old image only after a successful commit, clean
      up new files if the database work fails, allow for a failed delete
      after commit);
   2. stronger image validation (only JPEG, PNG and WebP, the decoded format
      rather than the extension or MIME type, decompression-bomb warnings and
      errors, tests of the 40-megapixel boundary and malformed uploads, the
      existing image kept when a replacement is invalid);
   3. atomic, auditable opening stock (`create_product()` in
      `transaction.atomic()`, only through `change_stock()`, rolled back if
      the movement fails, tests that 0 makes no movement and a positive
      amount exactly one).
3. "Looks good make it pass and move to next red phase" (cycle 1's test
   approved).
4. "make it pass and finish the phase" (cycle 2's test approved).

### Summary

- **Outcome:** staff add products at `/dashboard/products/new/` and edit them
  at `/dashboard/products/<pk>/edit/`: title, category, description, price,
  an optional photo, alt text, low-stock threshold and the Active checkbox.
  Adding takes an "Opening stock" that is recorded through `change_stock()`
  as one receive movement. Editing shows stock as text with a "Manage stock"
  link and never writes it. Photos are checked from their contents, resized
  to at most 800 px wide, re-compressed, stripped of metadata and stored once
  under a random name. There is no delete; unticking Active hides a product
  from the catalog, search and carts, and past orders are unchanged. 987 tests
  pass (890 before; 97 new), 99% coverage. `ruff check` and
  `ruff format --check` are clean. All 6 acceptance criteria are ticked. Not
  committed when this entry was written.
- **Changes:**
  - `catalog/images.py`: Pillow opens uploads with only its JPEG, PNG and
    WebP readers (MPO camera JPEGs count as JPEG); new 40-megapixel limit;
    decompression-bomb warning and error refused; recognised but broken files
    refused as damaged; new `prepare_product_image()` (full decode, EXIF
    rotation, ≤ 800 px wide, re-compressed in its own format, metadata
    dropped, colour profile kept); `inspect_image()`, `ImageInfo`.
  - `catalog/forms.py`: `ProductImageField`, which validates and then returns
    the prepared copy, so the work happens before any transaction.
  - `catalog/services.py` (new): `create_product()` (atomic, stock must start
    at 0, opening stock through `change_stock()`) and `update_product()`
    (`EDITABLE_FIELDS` only, never stock). Both store a new photo before the
    transaction and delete it if the database work fails; a replaced or
    removed photo is deleted after commit, and a failed delete is logged.
  - `catalog/admin.py`: uses `ProductImageField`, and saves through
    `create_product()` / `update_product()`.
  - `dashboard/forms.py`: `ProductForm` (labels, help, error wording,
    threshold 0–10,000, `remove_image`, alt text following a renamed title,
    the saved values for the page) and `ProductCreateForm` (`opening_stock`).
  - `dashboard/views.py`, `dashboard/urls.py`: `ProductCreateView` and
    `ProductUpdateView` (GET/POST only); `dashboard/tests/routes.py`
    registers both routes.
  - Templates: new `dashboard/product_form.html` (four fieldsets, submit
    once); "Add product" and "Edit" on `product_list.html`; "Edit product" on
    `product_stock.html`; the Products menu item current on every product
    page (`base.html`); `home.html` wording; new icons `plus.svg`, `pen.svg`
    (Font Awesome Free 6.7.2).
  - `tailwind/source.css`: styles for the file input; `static/css/site.css`
    rebuilt.
  - Tests: `dashboard/tests/test_product_rules.py` (TDD),
    `dashboard/tests/test_products.py`, `catalog/tests/test_services.py`
    (new); `catalog/tests/test_images.py` extended.
  - Docs: `architecture.md` (URLs, images, the field, the services, admin,
    the forms), `business-rules.md` (new Products and Product images
    sections), `frontend.md`, `testing.md`; `CLAUDE.md` current state; the
    plan's ticks.
- **TDD:** two behaviours, as the plan recommends.
  1. `test_image_upload_validation`: a renamed text file, a GIF and a real
     6 MB PNG are refused at the image field with a clear message, with no
     product and no file stored; a small PNG is accepted. RED: Django's
     default image field answered the text file with its vaguer "Upload a
     valid image…" message. GREEN: `ProductImageField`.
  2. `test_edit_form_cannot_change_stock`: posting `stock=999` is ignored and
     the other fields are saved, while a −3 adjustment that lands mid-request
     is kept (17, not the 20 the request had loaded). RED: `20 == 17`, because
     a plain `form.save()` writes every column. GREEN: `update_product()` with
     `update_fields`.
- **Decisions:**
  - Images are processed in the form field, before any transaction, and
    keep their format (JPEG q82, PNG optimised, WebP q80); GPS and camera
    metadata are removed; the limit is 40 megapixels.
  - Opening stock is 0–10,000; 0 records nothing.
  - On an edit, alt text that still equals the old title follows a new title.
  - After saving, staff go back to the product list with a message saying
    whether customers can see the product.
  - The add button is disabled after one click; there is no server-side
    guard against a duplicate product.
  - The edit page reads the saved product again for its heading, badges and
    stock, because a form with errors has already changed the in-memory one.
  - `seed_demo` is unchanged: its products (with photos, in orders and carts,
    plus the discontinued hoodie) already demonstrate the phase.
- **Deviations:** the user approved the brief with a list of required
  changes. Most were already planned; added because of it: deleting a stored
  photo when `create_product()` or `update_product()` fails, logging a failed
  delete after commit, the `DamagedImage` case, and tests for the
  40-megapixel boundary, malformed files, invalid replacements and the
  opening-stock rollback.
- **Sideways:**
  - The persistent access test failed straight away: `CreateView` and
    `UpdateView` also accept PUT. Both views were limited to GET and POST.
  - Cycle 1's first run also failed the GIF case, only because the page
    escapes the apostrophe as `&#x27;`; the test now unescapes (a mechanical
    fix, noted at the time).
  - While building the services, `/admin/` turned out to have the same
    stale-stock overwrite (a full-row save) since Phase 2, and it would also
    leave replaced photos behind. It now saves through the same services.
  - A cut-short PNG got the "isn't a JPEG, PNG or WebP" message; a
    `DamagedImage` case now gives "damaged or incomplete".
  - The rotation test expected 600 × 800, but a rotated 1600 × 1200 photo is
    1200 × 1600 and is then scaled to 800 × 1067; the expectation was wrong,
    not the code.
  - The price error for too many whole digits used Django's wording until a
    `max_whole_digits` message was added; the "choose the photo again" note
    didn't render from a template expression and moved to a form property.
  - `ruff` flagged one Yoda comparison in a test.

## 2026-12-01 — Buff Shop: Phase 12/18, Live search and category filter

### Prompts

1. The `/implement` skill, given `buff-shop phase 12`.
2. "Looks good move to development" (the brief and its decisions, no TDD).

### Summary

- **Outcome:** the catalog at `/` has a search box and a category drop-down.
  Search ignores case and matches part of a word in the title or description,
  and every typed word must match. It combines with the category, keeps the
  name sort and 12 per page, includes out-of-stock products and goes through
  `Product.objects.active()`. With JavaScript, results update 300 ms after
  typing stops (debounced htmx partial), and a `role="status"` line announces
  the count. Without JavaScript the same GET form reloads the page. Page
  links keep the search and category. 890 tests pass (848 before; 42 new),
  99% coverage. `ruff check` and `ruff format --check` are clean. All 4
  acceptance criteria are ticked. Not committed when this entry was written.
- **Changes:**
  - `catalog/models.py`: `ProductQuerySet.search(text)`, every word in title
    or description, case-insensitive, partial.
  - `catalog/forms.py` (new): `CatalogSearchForm` (`q`, cut to 100
    characters; `category` with "All categories").
  - `catalog/views.py`: `ProductListView` filters by the form's valid values,
    gives htmx the partial (but a history restore the full page), adds
    `Vary: HX-Request`, and shows an unbound form so an unknown category isn't
    an error.
  - Templates: `catalog/index.html` (the search form with the htmx upgrade,
    the `#catalog-status` live region, `#catalog-results`), new
    `catalog/_results.html` (grid, `{% querystring %}` page links, empty
    states), `catalog/_search_status.html`, `catalog/_search_update.html`;
    new icon `icons/magnifying-glass.svg` (Font Awesome Free 6.7.2).
  - `static/css/site.css`: rebuilt for the new grid class.
  - Tests: `catalog/tests/test_search.py` (new).
  - Docs: `architecture.md` (URL, `search()`, the form), `frontend.md` (the
    search pattern, `Vary` and history restore), `business-rules.md` (search
    rules, the SQLite case limit), `testing.md`; `CLAUDE.md` current state;
    the plan's ticks.
- **TDD:** skipped, as the plan recommends. Search is a read-only filter on
  the already-tested active-products helper. Ordinary view tests cover it,
  and four deliberate breaks of the view (no search, no category filter, no
  `Vary`, no history-restore check) were each caught.
- **Decisions:**
  - Every word must match, in any order and in either field ("medium hoodie"
    finds "Buff Hoodie – Medium").
  - The live region is a status line outside the swapped grid, updated out
    of band (the cart's pattern), so screen readers hear the count and not
    12 cards per keystroke.
  - `hx-replace-url` keeps the address bar in step without a history entry
    per keystroke, and `hx-sync="this:replace"` drops stale responses.
  - An unknown category is ignored, like the staff order filter's unknown
    status. Search text is cut to 100 characters.
  - The seed is unchanged: it already demonstrates search, description
    matches, the category filter, pagination ("a") and hidden inactive
    products. No category has more than 12 products, so a test covers
    category plus a second page.
  - Known limit: SQLite ignores case only for ASCII letters.
- **Deviations:** none; the brief was approved as written.
- **Sideways:** a dev-database spot check couldn't run because there is no
  `db.sqlite3` yet; the browser guide covers it. Everything else passed on
  the first run, so the mutation checks above confirmed the tests can fail.

## 2026-11-30 — Buff Shop: Phase 11/18, Authentication security and account management

### Prompts

1. The `/implement` skill, given `buff-shop phase 11`.
2. "Approved, proceed to the first test" (the brief, its decisions and the
   two TDD behaviours).
3. "Approved, make it pass and move to next red phase" (TDD test 1).
4. "Approved, make it pass and continue building the phase" (TDD test 2 and
   its exact 15-minute boundary).

### Summary

- **Outcome:** 5 failed logins lock that email (not the IP address) for
  exactly 15 minutes, with "Try again in N minutes." on the login page (HTTP
  429); unknown emails are locked identically, so nothing reveals who has an
  account. Customers edit their name at `/accounts/profile/` (linked from
  "Hi, <name>" in the header), change their password (this session stays,
  every other one ends), and reset a forgotten password by email ("Forgot
  your password?" on the login page): the same page for unknown emails, a
  one-time link printed readably in the console, and a completed reset ends
  old sessions and clears the lockout. `seed_demo` names Jordan as the
  lockout/reset demo customer and clears demo accounts' lockouts on every
  run. 848 tests pass (797 before the new tests), 99% coverage; `ruff check`
  and `ruff format --check` are clean. All 8 acceptance criteria ticked. Not
  committed when this entry was written.
- **Changes:**
  - `pyproject.toml`, `uv.lock`: `django-axes==9.1.0`.
  - `config/settings/base.py`: the `axes` app, its middleware (last) and
    backend (first); `AXES_*` settings (limit 5, 15 minutes, email only, the
    form's `username` field, fixed lock, reset on success, no access log);
    `axes.W006` silenced with the reason.
  - `accounts/lockout.py` (new): `LockoutHandler` (the lock ends at exactly
    15 minutes), `lockout_username()`, `lockout_response()`,
    `lockout_message()`, `minutes_left()`, `clear_lockout()`.
  - `accounts/emails.py` (new): `LongLinkEmail` and `ResetPasswordForm`, so
    the reset link isn't quoted-printable.
  - `accounts/forms.py`, `views.py`, `urls.py`: `ProfileForm`, `ProfileView`,
    `PasswordChangeView` and the four reset views (the confirm view clears the
    lockout); URLs `profile`, `password_change`, `password_reset*`.
  - Templates: `accounts/profile.html`, `password_change.html`,
    `password_reset_form.html`, `_done`, `_confirm`, `_complete`, the reset
    email (`accounts/emails/`); the lockout alert and "Forgot your password?"
    on `login.html`; the header greeting links to the profile.
  - `demo/seed.py`, `seed_demo` command: `LOCKOUT_DEMO_EMAIL` (Jordan),
    demo lockouts cleared each run and reported.
  - Tests: `accounts/tests/test_lockout_rules.py`, `test_lockout.py`,
    `test_profile.py`, `test_password_change.py`, `test_password_reset.py`;
    seed tests; `cart/tests/test_views.py` logs in through the login page
    instead of `client.login()`, which axes refuses.
  - `static/css/site.css`: rebuilt for the new templates' classes.
  - Docs: `architecture.md` (URLs, accounts, Phase 11 research findings),
    `business-rules.md`, `testing.md`, `workflow.md`, `CLAUDE.md`; the plan's
    Phase 11 criteria ticked.
- **TDD:** (1) five failures lock that email only, not another email from
  the same IP; (2) the lock ends after 15 minutes (with a controllable clock),
  is not extended by tries while locked, and counts down correctly. Test 2
  was red on the exact boundary: axes counts a failure while it is 15 minutes
  old *or newer*, so at 15:00 the right password was still refused.
- **Decisions:** axes 9.1.0 rather than the 9.0.0 noted in Phase 1; a fixed
  15-minute lock with a countdown, like the Phase 10 pickup pause (axes's
  default restarts it on every try); a successful login clears the count;
  axes's log of every successful login turned off; the lockout page is the
  login page with HTTP 429; a password change returns to the profile with a
  message instead of a separate page; reset links start with `SITE_URL`;
  Jordan is the demo customer (Alex has the cart, Sam the pickup order). No
  limit on reset-email requests (not in the PRD).
- **Deviations:** none; every recommendation was approved as proposed.
- **Sideways:** reading the axes source before building showed that its
  default username field (`email`) would never match the login form's
  `username` field, that `client.login()` stops working, and that its
  `axes.W006` warning would fail the `check --deploy` test. The 15:00
  boundary was predicted from the source and confirmed red. The profile page
  showed a refused name in the header ("Hi, Patricia" never saved) because
  `UpdateView` named its object `user`, replacing the logged-in user; caught
  by a test and fixed with `context_object_name`. Django 6.1 printed the
  reset email as quoted-printable, breaking the link with "=" in the
  console; caught by a test and fixed with `LongLinkEmail`. A log-privacy test
  first failed on factory_boy's own debug lines, not the app's. About ten
  leftover `tailwind --watch` processes kept rewriting `site.css` unminified
  whenever a template changed; they were left running and the stylesheet was
  rebuilt with `tailwind build`.

## 2026-11-30 — Buff Shop: Phase 10/18, Pickup verification by typed code

### Prompts

1. The `/implement` skill, given `buff-shop phase 10`.
2. A list of extra requirements to fold in before building: rate limiting of
   failed pickup lookups and confirms; staff checks and CSRF on both
   endpoints on their own; the fixed demo code kept out of production; the
   status UPDATE and history row in one transaction; tests that handover,
   duplicate and concurrent confirms, and refused cancels never change stock;
   no pickup code in logs, request-body logging, exception reports, analytics
   or URLs; length and character checks before any lookup; one normalised
   code identifying one order, with ambiguous matches failing safe; keyboard,
   screen-reader, focus and no-JavaScript tests; an idempotent seed; and an
   order changing between the preview and Confirm Handover. "Other than that
   proceed to the first test only stopping at red."
3. Approved TDD test 1 and the revised design with its migration, adding:
   check quantities and the total to collect in test 1; concurrency-safe rate
   limiting with a regression test; a unique constraint as well as the format
   rule; inspect existing codes before migrating and never regenerate them;
   cleanup of expired failure rows; a raw input length cap; no single
   misconfigured flag enabling the demo code; the pause ending on its own;
   malformed input unable to get round the pause; and documented operational
   requirements for proxies, monitoring and error reporting. "Make the test
   pass and move to the next red phase."
4. Approved TDD test 2 with four changes: new wording for the malformed-code
   message (and a check that its example ABC-234 is a valid code); rejected
   codes never show the customer, items, total or Confirm Handover; the
   migration pre-check also catches duplicate codes and reports order numbers
   only; every rejection tested as both a plain POST and htmx. Then standing
   approval for the remaining RED → GREEN → REFACTOR cycles and the rest of
   the phase, stopping only for a major architectural change, a destructive
   migration, an unresolved security hole, a PRD conflict or a change to
   approved behaviour, and a full completion report at the end.

### Summary

- **Outcome:** staff hand orders over at `/dashboard/pickup/`. Typing a code
  (any case, with or without the hyphen) shows a Ready order's customer,
  "quantity × item" lines and "Total to collect", with Confirm Handover;
  every other code gets an exact reason (not valid, not found, already used,
  cancelled, not ready yet). Confirm Handover checks the code again and is
  the only way to Picked Up: one conditional UPDATE and one history row in
  one transaction, no stock change. After 10 failed checks or confirms in 15
  minutes a staff member is paused, even for correct codes, until the window
  passes. Codes stay out of URLs, logs and exception reports. Works with and
  without JavaScript. `seed_demo` adds a Picked Up order and gives Sam's Ready
  order the documented code `K7F-29Q` in development only. 796 tests pass
  (675 before the new tests), 99% coverage; `ruff check` and `ruff format
  --check` are clean. All 7 acceptance criteria ticked. Not committed when
  this entry was written.
- **Changes:**
  - `orders/codes.py`: `normalize_pickup_code()`, `is_valid_pickup_code()`,
    `MAX_TYPED_PICKUP_CODE_LENGTH` (20).
  - `orders/services.py`: `check_pickup_code()`, `confirm_handover()`,
    `PickupCheck`/`PickupOutcome`/`HandoverRefused`, the per-staff pause
    (`PICKUP_FAILURE_LIMIT`, `PICKUP_FAILURE_WINDOW`) with expired-row
    cleanup, the ambiguity guard; `change_status()`'s UPDATE and history
    insert moved into `_apply_status_change()`, shared with the handover.
  - `orders/models.py`, `orders/migrations/0003_pickup_verification.py`:
    `PickupFailure` (staff member and time, never the code) and the
    `orders_order_pickup_code_normalised` constraint, after a pre-check that
    stops the migration with order numbers (never codes) if any existing code
    breaks the format or clashes once normalised. The dev database had no
    orders, so nothing conflicted.
  - `config/error_reports.py` (new), `config/settings/base.py`: an exception
    reporter filter that masks the posted code in every traceback frame and
    hides `*PICKUP_CODE*` settings.
  - `dashboard/views.py`, `forms.py`, `urls.py`: `PickupView`,
    `PickupConfirmView`, `PickupCodeForm`; `never_cache` and
    `sensitive_post_parameters("code")`; 429 without JS when paused.
  - Templates: `dashboard/pickup.html`, `_pickup_result.html` (new; a polite
    live region, a focusable heading in every state, focus and clearing after
    a swap); "Pickup" in the menu, a home card, a link in the Ready order
    note.
  - `config/settings/dev.py`: `DEMO_PICKUP_CODE`. `prod.py`: docstring
    pointer to the operational requirements.
  - `demo/seed.py`, `seed_demo.py`: Jordan's order handed over through
    `confirm_handover()`; `demo_pickup_code()` requires `ALLOW_DEMO_SEED`,
    `DEBUG` and `DEMO_PICKUP_CODE` together; the command names the order with
    the known code, never the code. Ran twice on the dev database: the second
    run created nothing.
  - `tailwind/source.css`: also scans `dashboard/` (the form widget's
    classes); `static/css/site.css` rebuilt.
  - Tests (new): `dashboard/tests/test_pickup_rules.py` (TDD),
    `test_pickup.py`; `orders/tests/test_handover.py`,
    `test_pickup_rate_limit.py`, `test_pickup_concurrency.py`,
    `test_pickup_codes.py`; `config/tests/test_error_reports.py`. Updated:
    `dashboard/tests/routes.py`, `test_orders.py`, `demo/tests/test_seed_demo.py`,
    `config/tests/test_settings.py`.
  - Docs: `business-rules.md` (pickup rules and "Keeping pickup codes
    private", including what a deployment's proxy, monitoring and error
    tracker must do), `architecture.md`, `frontend.md`, `testing.md`,
    `workflow.md`, `CLAUDE.md`; plan ticked.
- **TDD:** (1) a typed code in three forms matches a Ready order, showing the
  customer, item quantities and total, plain and htmx; (2) six rejections
  with their exact messages, never showing the customer, items, total or
  Confirm Handover, plain and htmx; (3) Confirm Handover twice records one
  pickup, the second says "already used", and stock is untouched. Each was
  seen failing on an assertion first.
- **Decisions:** the code is only ever POSTed (keeps it out of request logs
  and browser history); Confirm Handover re-sends and re-checks the code
  rather than trusting an order number; every non-Ready result counts towards
  the pause, a blank field doesn't; paused attempts aren't counted so the
  pause can't become permanent; the pause is per staff member; failures
  expire at exactly 15 minutes; an ambiguous match gets its own "Can't be
  used" outcome and an error log; the history reason is "Pickup code checked
  at handover"; the Jordan order uses the handbook and a T-shirt.
- **Deviations:** the user added the extra requirements in prompts 2–4
  (rate limiting, extra constraints, privacy hardening, the documented ops
  requirements, the new malformed message, plain + htmx for every rejection)
  and gave standing approval after rule 2 instead of stopping per test.
- **Sideways:**
  - The test helper didn't decode HTML entities, so "can't" failed to match
    `can&#x27;t`; fixed in the helper.
  - Expiring failures with `<` kept a pause alive at exactly 15 minutes; the
    resume test caught it, switched to `<=`.
  - The first naive-race check failed for the wrong reason (ABC-240/241
    contain 0 and 1, so were invalid, not wrong); the test now uses only
    alphabet characters, and the naive version fails for the right reason.
  - Planning the exception-report test showed Django's `sensitive_variables`
    doesn't cover deeper frames (e.g. `QuerySet.filter(pickup_code=…)`) or
    the dev `DEMO_PICKUP_CODE` setting; added the project filter, checked to
    leak with Django's default filter and not with ours.
  - With JavaScript on, a blank code swapped in an empty result; a weak test
    (`or htmx`) had hidden it. The partial now shows form errors, and the
    test checks both paths.
  - Tests quoting the code in source failed because reports quote source
    lines; the test builds the value at runtime.
  - Tailwind didn't scan `dashboard/`, so the field's `font-mono` and
    `tracking-widest` were missing from the CSS; added the source.
  - Seed tests expected Lab Safety Goggles to have no checkouts (Alex's cart),
    so Jordan's handed-over order uses other products.

## 2026-11-30 — Buff Shop: Phase 9/18, Staff order history and Ready email

### Prompts

1. The `/implement` skill, given `buff-shop.md phase 9`.
2. "Looks good move onto tests" (approved the brief, its decisions and the two
   TDD behaviours).
3. "Looks good make this one pass and move to next red test" (approved TDD
   test 1 at RED).
4. "Looks good move to development" (approved TDD test 2 at RED, then the rest
   of the phase).

### Summary

- **Outcome:** the staff order page now shows the order's full status history,
  newest first: when, old → new status, who (name plus "customer" or "staff")
  and reason, ending with "Placed" at checkout. Every move into Ready for Pick
  Up emails the customer a plain-text "ready for pick up" email with the order
  number, items, total and a link to their order page, never the pickup code.
  It is sent only after the change is saved, prints to the console in
  development, and a failed send is logged without the code while the order
  stays Ready. `seed_demo` histories now include staff undos, and a fresh seed
  prints 2 Ready emails. 655 tests pass (600 before), at 99% coverage. `ruff
  check` and `ruff format --check` are clean. Not committed when this entry was
  written.
- **Changes:**
  - `orders/emails.py` (new): `ready_email()` builds the email from a short
    list of safe values (never the order), `send_ready_email()` sends it,
    catches any failure and logs it as "Couldn't send the Ready for Pick Up
    email for order BUF-…".
  - `templates/orders/emails/ready_subject.txt`, `ready_body.txt` (new):
    plain text, autoescape off, lines under 78 characters.
  - `orders/services.py`: `change_status()` queues the email with
    `transaction.on_commit(..., robust=True)` on every move into Ready.
  - `dashboard/views.py`, `templates/dashboard/order_detail.html`: `history`
    in `staff_order_context()` and the "Status history" table (labelled,
    scrollable region; arrows and dashes hidden from screen readers, with
    "to" and "No reason given" read instead).
  - `config/settings/base.py`: `SITE_URL` (links in emails) and `LOGGING`
    (each project app's logger to the console). `prod.py`: `SITE_URL` from
    `DJANGO_SITE_URL`, defaulting to `https://<first allowed host>`.
  - `demo/seed.py`: Sam's water bottle goes Preparing → Ready → Preparing,
    Jordan's first order Preparing → Placed; final statuses unchanged.
  - Tests: `orders/tests/test_ready_email_rules.py` (TDD) and
    `test_ready_email.py` (new); history and email tests in
    `dashboard/tests/test_orders.py`; seed history and email tests in
    `demo/tests/test_seed_demo.py`; `SITE_URL` tests in
    `config/tests/test_settings.py`.
  - `orders/tests/test_history_and_cancel_views.py`: one date check fixed (see
    Sideways).
  - Docs: `architecture.md`, `business-rules.md`, `testing.md`, `workflow.md`,
    `CLAUDE.md` (current state), and the Phase 9 ticks in the plan.
- **TDD:** (1) `test_ready_email_never_contains_pickup_code`: a move to Ready
  sends one email to the customer with the order number, and no form of the
  code (with or without the hyphen, any case). RED: no email was sent. (2)
  `test_email_failure_does_not_block_ready`: with a mail backend that always
  fails, the order ends Ready with one history row, the orders app logs one
  error naming the order, and the log has no form of the code. RED: only
  Django's generic on_commit warning was logged, so the test requires the log
  entry to come from the orders app.
- **Decisions:** the email is sent from `change_status()`, not the staff
  button, so every route into Ready (including Phase 17's override) sends it.
  The email links to the order page through a new `SITE_URL` setting. Staff's
  success message doesn't mention the email, since it can't know if the send
  worked. No "Override" label in the history yet (Phase 17), and no spreading
  demo orders across dates (Phase 16).
- **Deviations:** none; every recommendation was accepted as proposed.
- **Sideways:**
  - The first regression run failed
    `test_history_shows_date_items_total_and_status_newest_first`. It compared
    a UTC date with the page's Chicago date, so it failed every evening after
    6 pm Chicago time. It failed the same way on the unchanged code (checked
    with `git stash`), so it was an older bug, fixed by comparing local dates.
  - Seeding a scratch database showed the console email as quoted-printable
    (`=C3=97`, lines broken with `=`) because two sentences were over 78
    characters. The template was re-wrapped, and a test now checks the console
    shows readable 8-bit text.
  - `tailwind build` minified `site.css` into one line (a 1,227-line diff).
    Rebuilt with `--no-minify` to match the committed form; no CSS change was
    needed after all.
  - The new prod `SITE_URL` test first failed because `manage.py shell` prints
    an "objects imported" notice before the value; it now reads the last line.

## 2026-11-30 — Buff Shop: Phase 8/18, Staff order management

### Prompts

1. The `/implement` skill, given `buff-shop phase 8`.
2. "Yes continue to TDD only stopping on red" (approved the brief and the two
   TDD behaviours; stop only at each RED, not after GREEN).
3. "Looks good make it pass and move to next red phase" (approved TDD test 1
   at RED).
4. "make it pass and finish the phase" (approved TDD test 2 at RED).

### Summary

- **Outcome:** staff get `/dashboard/orders/` (every order, newest first, 25
  per page, filter links per status with counts) and an order page with the
  customer, items, total and status. On it: one "Mark as <next>" button
  (Placed → Preparing → Ready for Pick Up), one "Undo: back to <previous>"
  button, and a "Cancel order" form with a required reason the customer sees
  as "Cancelled by store: <reason>". Cancel restores stock. The dashboard menu
  shows "Orders (N)" for orders in Placed. Every action goes through
  `change_status()` and writes one history row. `seed_demo` now makes 6
  orders: 2 Placed, 1 Preparing, 1 Ready, 1 cancelled by the customer and 1
  by the store. 600 tests pass (519 before), at 99% coverage. `ruff check`
  and `ruff format --check` are clean. Not committed when this entry was
  written.
- **Changes:**
  - `orders/converters.py` (new): the `<order_number:…>` converter, moved out
    of `orders/urls.py` so `dashboard/urls.py` can use it too.
  - `orders/transitions.py`: `FLOW`, `next_step()` and `previous_step()` (the
    advance and undo targets, always checked with `is_allowed()`).
  - `orders/models.py`: `Order.objects.placed()`.
  - `orders/services.py`: `change_status()` refuses a staff cancel with a
    blank reason (`ValueError`).
  - `dashboard/views.py`, `urls.py`, `forms.py`: `OrderListView`,
    `StaffOrderDetailView`, and `OrderActionView` with `OrderAdvanceView`,
    `OrderUndoView` and `OrderCancelView` (POST only); `OrderActionForm`
    (hidden `status`) and `StaffCancelForm` (required reason). The home view
    passes a plain new-order count.
  - `dashboard/context_processors.py` (new) and `config/settings/base.py`:
    the lazy `placed_order_count` for "Orders (N)".
  - Templates: `dashboard/order_list.html` and `order_detail.html` (new);
    `dashboard/base.html` (Orders menu entry) and `home.html` (Orders card).
    `static/css/site.css` rebuilt.
  - `demo/seed.py`, `seed_demo.py`: `DemoMove` / `DemoOrder.moves`, two new
    orders and staff moves by Casey; the command lists each order with its
    status.
  - Tests: `dashboard/tests/test_order_rules.py` (the 2 TDD tests),
    `dashboard/tests/test_orders.py`, `orders/tests/test_steps.py`; five
    routes in `dashboard/tests/routes.py`; seed tests updated, plus new ones
    for the statuses, who made each move, and stock coming back on cancel;
    the Phase 7 test that cancelled without a reason replaced by one that
    expects the refusal.
  - Docs: `architecture.md`, `business-rules.md`, `frontend.md`,
    `testing.md`, `workflow.md`; `CLAUDE.md` current state; plan criteria
    ticked.
- **TDD:** (1) `test_staff_cancel_requires_reason`: an empty and a blank
  reason are refused with nothing changed; with a reason the order is
  Cancelled, stock is back and the customer's page shows "Cancelled by store:
  Damaged in storage". It was red because the reason was still optional (302
  instead of 200). (2) `test_stale_status_change_is_refused`: two staff, both
  seeing Placed, click advance; the order ends Preparing with one history row
  and the second gets "has changed since you opened it". Each was shown at
  RED and approved.
- **Decisions:**
  - Staff pages never show the pickup code, because staff must check the code
    the customer brings.
  - Every action form carries the status the page showed, and the move is
    made from it only. That is what stops a double click skipping a status.
  - Advance, undo and cancel are three POST-only routes that redirect back
    with a message. Cancel sits on the order page, not a separate
    confirmation page, because typing a reason is already deliberate.
  - A blank staff reason is refused by the form and by `change_status()`, so
    later callers (Phase 14's "cancel these too") can't skip it.
  - An unknown `?status=` shows every order.
  - The demo store cancel is from Preparing, with a customer-facing reason.
- **Deviations:** none. The brief and both RED tests were approved as
  written.
- **Sideways:**
  - The scaffolding already contained the stale-status protection, so TDD
    test 2 would have passed at once. To get an honest RED, the view was
    switched to a naive version (target from the current DB status) and the
    user was told; GREEN restored the one line.
  - Django drops `Meta.ordering` from a query with an aggregate (`Sum` for
    the item count), so the list wasn't newest first and pagination warned.
    Caught by the ordering test; fixed with an explicit `order_by()`.
  - `pluralize` can't read the lazy count, so the home page said "2 new
    order". Caught by a test; the home view now passes a plain number.
  - A Ready demo order first used Lab Safety Goggles, which broke the same
    two seed tests as in Phase 7. Switched to the business analytics text.
  - `static/css/site.css` was already modified before the phase (an
    unminified watcher build); `tailwind build` replaced it with the normal
    minified build.
  - The seed was run twice on a scratch database and media folder in the
    scratchpad, so the real `db.sqlite3` and `media/` weren't changed.
  - The README status line still says Phases 1–3; it wasn't in this phase's
    scope and was left as it was.

## 2026-11-29 — Buff Shop: Phase 7/18, Order history and customer cancel

### Prompts

1. The `/implement` skill, given `buff-shop.md phase 7`.
2. "Looks good move to TDD only stopping at RED" (approved the brief and the
   three TDD behaviours; stop only at each RED, not after GREEN).
3. "Looks good move to next test" (approved TDD test 1 at RED).
4. "Looks good move to the last red test" (approved TDD test 2 at RED).
5. "Looks good move to development" (approved TDD test 3 at RED).

### Summary

- **Outcome:** customers get "My orders" (`/orders/`), newest first, 10 per
  page, with date, items, total and status, including who cancelled. The
  order page adds a status history and, while the order is Placed, a
  "Cancel order" link to a confirmation page. The transition table
  (`orders/transitions.py`) and `change_status()` are now the only way to
  change an order's status. Each change is one conditional UPDATE, writes one
  append-only `OrderStatusChange`, and on a cancel restores stock through
  `change_stock()`. `seed_demo` adds a fourth order, for Jordan, cancelled by
  the customer. 519 tests pass (391 before), at 99% coverage. `ruff check`
  and `ruff format --check` are clean. Not committed when this entry was
  written.
- **Changes:**
  - `orders/transitions.py` (new): `Actor` (customer / staff / pickup),
    `TRANSITIONS` and `is_allowed()`.
  - `orders/models.py`: `CancellationSource`;
    `Order.cancellation_source` / `cancellation_reason`, with a DB
    constraint tying them to the Cancelled status and `.cancellation_display`;
    `OrderStatusChange` (append-only, old ≠ new constraint). Migration
    `0002_status_history`.
  - `orders/services.py`: `change_status()`, `TransitionRefused`,
    `StaleStatus`, `CUSTOMER_CANCEL_REASON`.
  - `orders/views.py`, `orders/urls.py`: `OrderListView` (`orders:list`),
    `OrderCancelView` (`orders:cancel`, GET confirm and POST), and the order
    page's `can_cancel` and `history`.
  - Templates: `orders/list.html`, `orders/cancel.html` and
    `orders/_status.html` (new); `orders/detail.html` (status with who
    cancelled, cancel link, status history, and the code and QR hidden once
    Cancelled or Picked Up); `base.html` ("My orders" in the header).
    `static/css/site.css` rebuilt.
  - `demo/seed.py`, `seed_demo.py`: `DemoOrder`, with Jordan's cancelled
    order; `demo_order_units()` leaves out cancelled orders; new output line.
  - Tests: `orders/tests/test_status_rules.py` (the 3 TDD tests),
    `test_change_status.py`, `test_history_and_cancel_views.py`;
    `OrderFactory(status=…)`; seed tests updated, plus a new one for the
    cancelled order; `walk_fixture_urls.py` includes the orders URLs.
  - Docs: `architecture.md`, `business-rules.md`, `frontend.md`,
    `testing.md`, `workflow.md`; `CLAUDE.md` current state; plan criteria
    ticked.
- **TDD:** (1) `test_transition_table`, 75 cases (every from/to/actor), checked
  against the test's own copy of the PRD's list; it was red with an empty
  table. (2) `test_status_change_writes_history`: one row with customer,
  time, Placed → Cancelled and "Cancelled by customer". (3)
  `test_customer_cancel_restores_stock`: +2 stock and one cancel movement
  linked to the order. Each was shown at RED and approved.
- **Decisions:**
  - Customer cancel uses a confirmation page, not a one-click button,
    because a cancel can't be undone.
  - Picked Up is in the table for the pickup actor only, and
    `change_status()` refuses that actor. Phase 10 adds the real route.
  - The staff-cancel reason is left to Phase 8, so its TDD test still starts
    red. The override is left to Phase 17.
  - Customers see staff changes as "Buff Shop", never a staff name.
  - `change_status()` also refuses a customer acting on someone else's
    order, and a non-staff "staff" user, as a backstop to the views.
  - Cancelled and Picked Up orders hide the pickup code and QR on the order
    page.
- **Deviations:** none. The brief and all three RED tests were approved as
  written.
- **Sideways:**
  - The first GREEN attempt for test 1 failed 4 cancel cases on the new DB
    constraint (a cancelled order must say who cancelled it). Fixed by
    saving the cancellation source in the same UPDATE.
  - The cancelled demo order first used Lab Safety Goggles, which broke two
    seed tests (Alex's cart and the goggles' exact history). Switched to the
    T-shirt.
  - One view test expected a raw apostrophe in a message that Django
    escapes (`&#x27;`); a mechanical fix to the test.
  - The seed was run twice on a scratch database (in the scratchpad, through
    a temporary settings file that was then deleted) so the real
    `db.sqlite3` wasn't changed.

## 2026-11-23 — Buff Shop: Phase 6/18, Checkout

### Prompts

1. The `/implement` skill, given `buff-shop.md phase 6`.
2. "Looks good move to development" (approved the brief and the three TDD
   behaviours).
3. "Approved, move past green and only stop on red" (approved TDD test 1 at
   RED).
4. "Looks good move to next red phase" (approved TDD test 2 at RED).
5. "Looks good I also approve of the wrap change as written" (approved TDD
   test 3 at RED, plus wrapping its crash so it is reported as a test
   failure).

### Summary

- **Outcome:** a new `orders` app. "Place Order (Pay at Pickup)" on the cart
  page creates the order in one transaction:
  - every cart line is tried through `change_stock()`, and every short item
    is collected
  - if any item is short, everything rolls back, the cart is unchanged, and
    the cart page lists every short item
  - on success, lines snapshot the name and price, and the order gets a
    `BUF-<year>-<5 digits>` number and a random, unique pickup code
  - the cart is emptied, and the customer lands on the order page with the
    code (`K7F-29Q`) and its QR code

  Double submits are blocked in the browser (the button is disabled) and on
  the server (a one-time token, unique on the order). `seed_demo` places 3
  Placed orders through the real checkout. 391 tests pass (321 before), at
  99% coverage. `ruff check` and `ruff format --check` are clean. Not
  committed when this entry was written.
- **Changes:**
  - `orders/` (new):
    - `models.py`: `OrderStatus`, `Order` (unique number, pickup code and
      token), `OrderLine` (name and price snapshots), `OrderNumberSequence`
      (per year), `Order.objects.for_user()`.
    - `codes.py`: the 32-character alphabet without 0/O/1/I, and
      `new_pickup_code()` using `secrets`.
    - `services.py`: `place_order()` with `PlacedOrder`, `ShortItem`,
      `CheckoutRefused`, `EmptyCart`, `StaleSubmission`, and the
      collision retry.
    - `qr.py`: `qr_png()` (290 px PNG). `forms.py`: `CheckoutForm`.
    - `views.py`: `PlaceOrderView`, `OrderDetailView` (also the
      confirmation), `OrderQRView`. Both order pages are `never_cache` and
      give 404 for other users' orders.
    - `urls.py`: an order-number path converter. Migration `0001_initial`.
  - `orders/tests/` (new): `test_checkout_rules.py` (the 3 TDD tests),
    `test_place_order.py`, `test_concurrency.py` (real threads),
    `test_views.py`, `test_models.py`, `factories.py`.
  - `stock/models.py`, `stock/services.py`: `StockMovement.order` and a DB
    constraint: checkout and cancel rows have an order, and receive and
    adjust rows don't. `change_stock(order=...)` enforces the same rule.
    Migration `0002_stockmovement_order`. `stock/tests/test_change_stock.py`:
    3 new tests.
  - `cart/views.py`: `cart_context()` adds a fresh `CheckoutForm`.
    `templates/cart/_cart.html`: the Place Order form.
    `templates/cart/detail.html`: the short-item alert and the
    disable-after-one-click script.
  - `templates/orders/detail.html` (new). `templates/icons/qrcode.svg`,
    `receipt.svg` (Font Awesome 6.7.2). `tailwind/source.css`: `disabled:`
    styles on `.btn`. `static/css/site.css`: rebuilt.
  - `config/settings/base.py`, `config/urls.py`: the `orders` app and
    `/orders/`. `pyproject.toml`, `uv.lock`: `qrcode==8.2`.
  - `demo/seed.py`, the `seed_demo` command: `DEMO_ORDERS` (2 for Sam,
    1 for Jordan), placed only for a customer with no orders and an empty
    cart. Order numbers are printed, codes never.
    `demo/tests/test_seed_demo.py`: one test updated, 5 new.
  - `docs/architecture.md`, `business-rules.md`, `frontend.md`,
    `testing.md`, `workflow.md`, `CLAUDE.md`: the orders app, checkout
    rules, URLs, seed and tests. `plans/buff-shop.md`: all eight Phase 6
    criteria ticked.
- **TDD:**
  - `test_checkout_with_short_items_changes_nothing`: RED, because checkout
    stopped at the first short item. Beta was named, but Gamma never was.
    GREEN: every line is tried, and the refusal comes after the loop.
  - `test_repeated_submission_creates_one_order`: RED, because the second
    post went to `/cart/` ("Your cart is empty") instead of the order. The
    token wasn't checked, and only the emptied cart prevented a duplicate.
    GREEN: the token is looked up first, inside the locked transaction.
  - `test_pickup_code_retries_on_collision`: RED was an `IntegrityError` on
    the unique pickup code. With the user's approval, it was wrapped as
    `pytest.fail("Checkout crashed instead of drawing a new code")`. GREEN:
    each new code is checked against all orders under the write lock, with
    up to 10 draws.
- **Decisions:**
  - The order page `/orders/<order_number>/` is the confirmation. The QR is
    a PNG at `/orders/<order_number>/qr/`. Both are owner-only (404) and
    `never_cache`.
  - A short-item refusal shows the cart page again (status 200) with a
    `role="alert"` list.
  - Only the ordered lines leave the cart. A hidden discontinued line stays
    hidden.
  - There's no status-history row at checkout; `OrderStatusChange` arrives
    with the transition table in Phase 7.
  - The order-number year is the shop's local year (America/Chicago).
  - A token that belongs to another user's order is refused as "out of
    date".
  - The demo orders use only well-stocked products, so the demo stock
    statuses don't change. Those products end a few units below
    `DemoProduct.stock`.
- **Deviations:** none overridden. The user approved wrapping TDD test 3's
  crash as a test failure.
- **Sideways:**
  - My first draft of `test_place_order.py` had a leftover broken
    placeholder loop in the duplicate-constraint test. I caught it before
    running and replaced it with a parametrised test.
  - `test_an_empty_cart_has_no_place_order_button` failed at first: it
    matched the words "Place Order" in the script's comment. It now checks
    for the button text and the form action.
  - Two new seed tests failed at first. One tried to delete seeded orders,
    which the stock history's PROTECT link rightly refuses. The other was
    convoluted. Both were rewritten to set up the database before the first
    seed.
  - `ruff check` flagged import spacing in `orders/services.py`, which
    `--fix` corrected.
  - The seed's idempotency was checked on a copy of the dev database in the
    scratchpad (migrate, then seed twice: 3 orders, then none). The real
    `db.sqlite3` wasn't touched.

## 2026-11-18 — Buff Shop: Phase 5/18, Cart

### Prompts

1. The `/implement` skill, given `buff-shop.md phase 5`.
2. Five adjustments to the brief before building (pasted):
   1. Keep stock changes and cart changes separate: adding, updating and
      removing change only cart lines; stock is deducted only at checkout
      through `change_stock()`.
   2. Strengthen quantity validation: an integer; at least 1 when adding;
      capped at current stock; never above the database field's maximum;
      0 explicitly means remove; negatives rejected, not read as remove.
      `set_quantity()` returns a structured result with the final quantity
      and whether it was capped or removed.
   3. Make `Cart.add()` and `Cart.set_quantity()` safe against simultaneous
      requests: the unique (cart, product) constraint in the database,
      concurrent creation of the same line handled, no reliance on a
      previously loaded quantity, and the stock check and cart update kept
      consistent.
   4. "Cart (N)" is the total quantity of active items, not the number of
      lines; inactive products don't count; an empty cart shows Cart (0);
      the count is calculated efficiently.
   5. Pin and verify htmx: exact version, verified release and licence, no
      CDN at runtime, CSRF on every modifying request, a plain HTML fallback.
      Stay on htmx 2.x; don't pick a future or prerelease version just
      because its number is higher.
3. "Looks good move to next" (approved TDD test 1 at RED).
4. "Ok lookks good move past green and only stop on red" (after test 1 went
   GREEN).
5. Approved TDD test 2 at RED, with one detail: filter inactive products
   consistently in `contents()`, `item_count()` and the header count, and
   keep the `CartLine` rows so a reactivated product reappears. "Other than
   that move onto development."

### Summary

- **Outcome:** a new `cart` app. Logged-in users add products from the
  catalog and change quantities on `/cart/`. With htmx, the line and cart
  totals update without a reload and are announced in a live region.
  Without JavaScript, the same forms post normally and redirect back with a
  message. Every written quantity is capped at current stock, the customer is
  told, and the cart never changes stock. Discontinued products are hidden
  and not counted, but their lines are kept. The header shows "Cart (N)" in
  total active units. `seed_demo` fills Alex's cart. 321 tests pass (232
  before), at 99% coverage. `ruff check` and `ruff format --check` are clean.
  Not committed when this entry was written.
- **Changes:**
  - `cart/` (new):
    - `models.py`: `Cart`, `CartLine` with unique and quantity ≥ 1
      constraints, `CartUpdate`, `CartContents`, and `Cart.add()` /
      `set_quantity()` with capping, validation and `MAX_LINE_QUANTITY`.
      `CartLine.objects.active()`, `contents()` and `item_count()` go
      through `Product.objects.active()`.
    - `forms.py`, and `views.py` with `CartView`, `AddToCartView` (safe
      `next` redirect) and `CartLineView` (an htmx partial or a no-JS
      redirect).
    - `urls.py`, `context_processors.py` (a lazy one-query header count),
      `admin.py`, and migration `0001_initial`.
  - `cart/tests/`:
    - `test_cart_rules.py`: the 2 TDD tests.
    - `test_models.py`: rules, validation, no stock changes, constraints,
      reactivation.
    - `test_views.py`: login, persistence, add, no-JS and htmx paths, live
      region, CSRF, header count and its query cost.
    - `test_concurrency.py`: real threads.
    - `factories.py`.
  - `static/vendor/htmx/htmx-2.0.11.min.js` and `LICENSE` (new): taken from
    the npm tarball, whose SHA-512 matched the registry's `integrity`; 0BSD
    licence. `config/tests/test_htmx.py` pins the SHA-256 and version, and
    checks that only the local copy loads and that the CSRF header is set.
  - `templates/base.html`: htmx (`defer`, SRI), the `hx-headers` CSRF token,
    the "Cart (N)" link, and a warning style for messages.
    `templates/cart/` (new): `detail.html`, `_cart.html`, `_status.html`,
    `_update.html`. `templates/catalog/index.html`: "Add to cart" for
    in-stock products, "Log in to order" for visitors.
    `templates/icons/`: `cart-shopping.svg` and `trash-can.svg` (Font Awesome
    6.7.2).
  - `config/settings/base.py`: the `cart` app and its context processor.
    `config/urls.py`: `/cart/`.
  - `demo/seed.py`, `demo/management/commands/seed_demo.py`: Alex's cart (5
    active units plus a hidden discontinued line), filled only when it's
    empty. `demo/tests/test_seed_demo.py`: 4 new tests.
  - `dashboard/tests/walk_fixture_urls.py`: includes `cart.urls`, because
    the header now links to the cart.
  - `static/css/site.css`: rebuilt.
  - `docs/architecture.md`, `business-rules.md`, `frontend.md`,
    `testing.md`, `workflow.md`, `CLAUDE.md`: the cart, htmx, the seed and
    the tests. `plans/buff-shop.md`: all six Phase 5 criteria ticked.
- **TDD:**
  - `test_cart_quantity_capped_at_stock`: RED saved 10 with stock 3. It
    passed once `set_quantity()` read stock in the same transaction and
    saved `min(requested, stock)`.
  - `test_cart_total_ignores_inactive_products`: RED showed the discontinued
    hoodie at $39.99. It passed once `contents()` and `item_count()` always
    applied `CartLine.objects.active()`.
- **Decisions:**
  - Add to cart puts in 1 and returns to the same catalog page.
  - Out-of-stock cards have no button. Visitors get "Log in to order".
  - A cap to 0 removes the line. Removing twice is harmless.
  - Viewing a cart never changes it. A line above stock gets a text warning
    instead.
  - The live region stays in the page and is updated out of band. Focus
    moves to the heading if the focused button was removed.
  - Quantity inputs have no `max` and the form has `novalidate`, so the
    server's message, not a browser tooltip, explains the cap.
  - `add()` uses conditional UPDATEs (`quantity + n WHERE quantity <= stock
    - n`, else set to stock), like the stock helper. `add()` and
    `set_quantity()` also refuse inactive products themselves.
  - htmx validation errors return 200, so htmx swaps them in.
  - Staff can use a cart too.
  - The cart uses current prices; Phase 6 takes the snapshot.
- **Deviations:** none overridden. The user's five adjustments and the
  inactive-lines detail were all adopted. On the htmx version, the
  recommendation was already 2.0.11 (npm's `latest`; 4.x is tagged `next`).
- **Sideways:**
  - The first full run had 1 failure:
    `dashboard/tests/test_walk.py::test_superuser_only_routes_refuse_plain_staff_but_admit_the_superuser`.
    Its fixture URL list renders the 403 page, whose header now links to
    `cart:detail`. Fixed by adding `cart.urls` to the fixture, as it already
    had for `catalog` and `accounts`. The walk's checks are unchanged.
  - Two test mistakes, fixed:
    - the anonymous GET case sent its data as a query string, so the
      `next=` URL didn't match
    - a redirect to `/?page=2` was followed when only one product existed
      (a 404 with no messages)
  - The concurrency tests were checked against a temporary naive
    read-then-write `add()`. It lost 2 of 4 simultaneous adds and accepted 6
    adds with stock 3, so both tests failed as they should. The check file
    was deleted.
  - Running `migrate` for the seed check also applied the Phase 4 `stock`
    migration, which the local dev database hadn't had yet. `db.sqlite3` is
    gitignored.
  - The full suite takes over 2 minutes, so the first run went to the
    background, and its cut-off output had to be re-run for the traceback.
  - Writing this entry through a shell heredoc failed on quoting (nothing
    was written), so it was saved with the editor tool instead.

## 2026-11-18 — Buff Shop: Phase 4/18, Safe stock helper, Receive Stock and Stock Adjustment

### Prompts

1. The `/implement` skill, given `buff-shop.md phase 4`.
2. Four adjustments to the brief before building (pasted):
   1. Make stock changes atomic, including history: validate, run the
      conditional update, read the resulting stock, create exactly one
      history row, and roll everything back if the history insert fails.
      Never let stock change without a history entry.
   2. Strengthen the conditional UPDATE: enforce `stock + :change >= 0` in
      SQL, not with a Python-side check, and verify exactly one row changed.
   3. Clarify validation: Receive is positive only with an optional reason;
      Adjustment is positive or negative with a required reason; zero is
      rejected; an adjustment beyond available stock is rejected. Enforce the
      10,000-unit limit server-side.
   4. Add ordinary tests for concurrency (two simultaneous deductions can't
      go negative), rollback (a failed history insert rolls back the stock
      update; a failed update writes no history), and repeated form
      submissions not duplicating a change. Verify real behaviour rather
      than assume IMMEDIATE works.
   Plus: keep `StockMovement` immutable; the admin read-only, and no
   ordinary code path may edit or delete history. Corrections are new
   adjustments.
3. "Everything looks good move to next" (approved TDD test 1).
4. "This looks good move to next" (approved TDD test 2).

### Summary

- **Outcome:** a new `stock` app with the one stock helper,
  `change_stock()`, and an append-only `StockMovement` history. A staff
  stock page at `/dashboard/products/<pk>/stock/` has Receive Stock, Stock
  Adjustment and the product's history, newest first. `seed_demo` brings new
  demo products to their stock through recorded receives and adjustments.
  232 tests pass (160 before), at 100% line and branch coverage. `ruff check`
  and `ruff format --check` are clean. Not committed when this entry was
  written.
- **Changes:**
  - `stock/` (new): `models.py` has `StockMovement`, `MovementKind`,
    `ImmutableHistoryError`, and a queryset that refuses `update()`,
    `bulk_update()` and `delete()`. The DB refuses a 0 change and a reused
    submission token. `services.py` has `change_stock()`, `InsufficientStock`,
    `DuplicateSubmission` and `MAX_STOCK_CHANGE`. `admin.py` is view-only.
    There is one migration, `0001_initial`.
  - `stock/tests/`: `test_change_stock.py` (the TDD rules, validation,
    rollback, tokens, immutability), `test_concurrency.py` (real threads)
    and `test_admin.py`.
  - `dashboard/forms.py` (new): `ReceiveStockForm` and
    `StockAdjustmentForm`, each with a one-time hidden token.
  - `dashboard/views.py`, `urls.py`, `tests/routes.py`: `ProductStockView`
    (`dashboard:product_stock`, GET/POST), registered with the access walk.
  - `templates/dashboard/product_stock.html` (new), plus a "Manage stock"
    link per row in `product_list.html`. Three Font Awesome icons (truck,
    sliders, clock-rotate-left).
  - `dashboard/tests/test_stock_page.py` (new): forms, validation, the
    refusal message, double posts, history order and pagination.
  - `demo/seed.py`, the `seed_demo` command and its tests: `DemoProduct.history`;
    new products start at 0 and reach their stock through the helper, and
    existing products get no history.
  - `conftest.py`: the test database is now a SQLite file with
    `synchronous=OFF` (see Sideways).
  - `config/settings/base.py`: `stock` installed.
  - `static/css/site.css`: rebuilt.
  - Docs: `architecture.md`, `business-rules.md`, `testing.md`,
    `workflow.md`, and the `CLAUDE.md` current state. The plan's Phase 4
    criteria are ticked.
- **TDD:** two behaviours, each seen RED on an assertion and then GREEN:
  (1) a change that would go negative is refused, and stock and history are
  unchanged; (2) a successful change writes exactly one history row with
  change, resulting stock, kind, user and time. The plan's third behaviour
  (the DB CHECK constraint) was already built and tested in Phase 2
  (`catalog/tests/test_models.py`), so it couldn't go RED and was left as an
  existing test.
- **Decisions:**
  - The helper raises `InsufficientStock` rather than returning `False`,
    so a caller can't ignore a refusal by mistake.
  - The `order` link on `StockMovement` waits for Phase 6.
  - One URL serves both forms, told apart by a hidden `action` field and
    form prefixes.
  - There is a 10,000-unit cap, enforced in the helper as well as the forms.
  - History shows 25 per page.
  - The helper stamps `created_at` itself.
  - `StockMovement` uses PROTECT for its product and user, so neither can
    be deleted while it has history.
  - The seed only writes history for products it creates, so an older
    `db.sqlite3` needs a fresh start to show it.
- **Deviations:** the user's four adjustments, plus immutability, were all
  adopted. Their SQL condition `stock + change >= 0` is implemented as the
  equivalent `stock >= -change`. The one-time submission token was added to
  make "repeated submissions can't duplicate" hold for double clicks, not
  only page refreshes. Because history became immutable, the planned
  backdating of seed history was dropped.
- **Sideways:**
  - The concurrency tests first failed with "database table is locked".
    Django's default in-memory shared-cache test database fails a waiting
    writer at once instead of honouring the busy timeout, so it doesn't
    behave like `db.sqlite3`. The fix was a file-based test database. That
    raised the suite from 79 s to 198 s; `synchronous=OFF` brought it to
    146 s.
  - A concurrency test was wrong: starting at 5, the deductions could
    legitimately dip below 0 depending on order. It now starts at 6 and
    checks that the history forms one unbroken chain.
  - To prove the concurrency tests aren't vacuous, a naive
    read-check-write helper was swapped in temporarily. All three tests
    failed, and the real helper was restored and checked byte-for-byte.
  - Two page tests were wrong at first. The double-post test expected one
    message where a real double click shows two. The history-order test
    patched `timezone.now`, but the model default had already captured the
    real function; the helper now sets `created_at` explicitly.
  - TDD test 2 first failed with `DoesNotExist` rather than an assertion,
    so an explicit count assertion was added before the `.get()`.
  - A bash heredoc failed on quoting while appending tests; the file was
    edited with the editor tool instead.

## 2026-11-18 — Polish: demo product photos, README sign-ins

### Prompts

1. "I am essentiallypolishing up some of what is already here can we get some
   images for my products these can really be anything as long as they are
   decent images that are CC0 or CC By or some free use derivative to act as
   a placeholder. Next can we update the README to include the new demo
   sign-ins append this session to PROMPTS.md as well"

### Summary

- **Outcome:** all 16 demo products have an openly licensed placeholder
  photo (13 distinct images; the four hoodie sizes share one), attached by
  `seed_demo`. The README lists the demo sign-ins and shows the current
  state of the app. 160 tests pass with 100% line coverage; `ruff check`
  and `ruff format --check` are clean. Not committed.
- **Changes:**
  - `demo/images/`: new. 13 JPEGs at 800 × 600 (about 880 KB in total) and
    `CREDITS.md`, with title, author, license and source link for each, and
    the changes made (cropped and resized). Six are CC0 and seven are
    CC BY 2.0.
  - `demo/seed.py`: every `DemoProduct` now requires an `image` and
    `alt_text` describing the photo. A product with no image, or whose file
    is missing from `media/`, gets its photo under a random name; an
    existing image is never replaced. The report counts photos attached.
  - `demo/management/commands/seed_demo.py`: prints "Product photos: N
    attached".
  - `conftest.py`: new. Every test stores media in a temporary folder.
  - `demo/tests/test_seed_demo.py`: photos are attached with alt text and
    random names, a rerun attaches nothing new, an existing image is kept, a
    missing file is replaced, and every photo is a valid JPEG at most 800 px
    wide that is credited in `CREDITS.md`.
  - `README.md`: a demo sign-ins table (role, email, password, what each
    can do) with a dev-only warning, the status updated to Phases 1–3,
    `seed_demo` as a setup step, browser checks for the catalog,
    dashboard and access refusals, and an image credits link.
  - `docs/images/home.jpg` replaces the outdated Phase 1 `home.png`, and
    `docs/images/dashboard-products.png` is new.
  - Docs: `docs/{architecture,frontend,testing,workflow}.md` describe the
    demo photos, their rules and the test media folder.
- **TDD:** none. This was seed data, images and documentation. The seed
  behaviour got ordinary tests.
- **Decisions:**
  - Photos are stored in the repo and attached by `seed_demo`, not uploaded
    by hand, so a fresh clone gets them. They are resized before
    committing, following the PRD's 800 px rule.
  - Photos were found through Openverse with the license filter set to
    CC0, public-domain mark and CC BY, and inspected on contact sheets.
    Rejected: photos with faces, other brands' logos (most hoodie results),
    and one with a knife beside the water bottle.
  - The hoodie photo is a CC0 shot of a red hoodie seen from behind,
    cropped. No product-style hoodie photo without branding was found on
    Openverse or Wikimedia Commons.
  - The safety goggles show the maker's small "uvex" mark, kept as normal
    for a product photo.
  - The README's home screenshot was replaced because it still showed the
    Phase 1 page; it is a JPEG because a PNG of the photos was 600 KB.
- **Deviations:** none. No follow-up questions were asked.
- **Sideways:**
  - The first `CREDITS.md` was written by a shell heredoc that ran the
    Markdown backticks as commands, blanking the file names. Caught by
    reading the output and regenerated with a quoted heredoc.
  - The first goggles crop cut the glasses out of the frame. Caught on the
    contact sheet and recropped.
  - One new test had an assertion that could never fail. It was rewritten
    to compare the stored image name before and after the rerun.
  - `static/css/site.css` showed as modified from an earlier
    `tailwind runserver` (an unminified watcher build). `tailwind build`
    restored it to the committed version.

## 2026-11-18 — Buff Shop: Phase 3/18, Dashboard shell and access control

### Prompts

1. The `/implement` skill, given `buff-shop.md phase 3`.
2. Approved the brief with adjustments: (1) the access test must cover more
   than GET and POST: detect other supported methods and make sure every
   method is protected, never assuming GET protection covers POST; (2)
   `/admin/` must refuse staff and customers on the server, keep normal
   admin for the superuser, and not break the Category and Product
   registrations; (3) keep the badge wording Out of Stock / Low Stock /
   In Stock, with Out of Stock counting toward the low-stock alert total
   while staying a separate status; (4) every new dashboard URL must have a
   URL name, a registered fixture for its parameters, an expected HTTP
   method and a staff authorisation test.
3. Approved RED 1, asking that OPTIONS and TRACE be handled carefully: if
   they can't reliably produce the login redirect, test that they are
   refused rather than weakening the requirement.
4. Approved RED 2, asking that the customer be created with
   `is_staff=False` and `is_superuser=False` explicitly.
5. Approved RED 3 and the recommendation to broaden tests 1 and 2: routes
   with no parameters are tested directly even if unregistered, routes with
   parameters must be registered, an unbuildable route is never silently
   skipped, and discovery must follow nested URL files recursively.

### Summary

- **Outcome:** staff get a `/dashboard/` home and a product list of every
  product with "In Stock" / "Low Stock" / "Out of Stock" and "Inactive"
  badges (icon plus words). One staff check guards the dashboard, `/admin/`
  is superuser-only, and a persistent access test walks every dashboard
  route with all eight HTTP methods. 155 tests pass with 100% line coverage;
  `ruff check` and `ruff format --check` are clean.
- **Changes:**
  - `dashboard/`: new app. `access.py` (`StaffRequiredMixin`,
    `SuperuserRequiredMixin`), `views.py` (home and product list, 25 per
    page, all products), `urls.py`.
  - `dashboard/tests/`: `walk.py` (route discovery, walk planning and the
    request checks), `routes.py` (the registry each new route must join),
    `test_access.py` (the persistent access test), `test_walk.py` and
    `walk_fixture_urls.py` (tests of the walk itself), `test_pages.py`.
  - `config/admin.py`, `config/apps.py`: new. A superuser-only admin site
    and login form, installed as the default `admin.site`;
    `config/settings/base.py` uses it in place of `django.contrib.admin` and
    adds the `dashboard` app. `config/urls.py` includes `/dashboard/`.
  - `config/tests/test_admin_site.py`: new. Anonymous, customer and staff
    refusal (pages, a data change, the admin login form) and full superuser
    access.
  - `accounts/tests/factories.py`: `UserFactory` sets `is_staff` and
    `is_superuser` to False explicitly.
  - Templates: `templates/dashboard/{base,home,product_list,_product_badges}.html`,
    `templates/403.html` ("Access denied"), a staff-only "Dashboard" link
    in `templates/base.html`, and icons `gauge`, `boxes-stacked`, `ban`.
  - `tailwind/source.css`: a `dash-link` utility. `static/css/site.css`
    rebuilt (it was an unminified watcher build before the phase).
  - Docs: `docs/{architecture,business-rules,frontend,testing}.md` and
    `CLAUDE.md`. The Phase 3 acceptance criteria are ticked in the plan.
- **TDD:**
  - `test_dashboard_routes_redirect_anonymous_to_login`: RED on an
    assertion (16 requests let through), then GREEN with the mixin.
  - `test_dashboard_routes_forbid_customers` and
    `test_every_dashboard_route_is_walkable` passed on first run, because
    the earlier GREEN or the correct registry already satisfied them. Each
    was shown failing on its assertion against a deliberate break (a check
    weakened to "logged in is enough"; two temporary bad routes), then
    restored.
- **Decisions:**
  - The staff check is a `UserPassesTestMixin` subclass placed first in
    each view's bases, so it runs in `dispatch()` for every method before
    any lookup.
  - Discovery covers the `dashboard` namespace and any route whose path
    starts with `dashboard/`.
  - The registry records methods, sample kwargs and `superuser_only`. The
    test finds routes on its own; the registry is a checklist it enforces,
    which is how the plan's "no hand-maintained list" criterion is met.
  - `/admin/` uses Django's documented custom-default-site pattern, and
    its login form also refuses non-superusers.
  - Staff product list: 25 per page, sorted by name, with columns Product,
    Status, Stock, Low-stock threshold, Price, Category in a scrollable
    region.
  - `seed_demo` needed no change: it already has inactive, low-stock and
    out-of-stock products, now checked by a dashboard test.
- **Deviations:**
  - The user's adjustments were all built: all eight methods walked;
    admin refusal tested for every role including form posts and login;
    the registry requirements; the explicit customer flags; broader
    tests 1 and 2 and the nested-include self-test.
  - OPTIONS and TRACE needed no special handling: they go through
    `dispatch()`, so they get the same login redirect and 403.
- **Sideways:**
  - The RED 3 demonstration showed that tests 1 and 2 skipped an
    unregistered, unguarded route, and only test 3 caught it. Raised with
    the user and fixed by broadening the walk; the same bad routes then
    failed all three tests.
  - The fake URL setup for the walk self-tests lacked the catalog URLs,
    which the new 403 page links to. One self-test errored until they were
    added.
  - Screenshots at 1280 px and 360 px showed the threshold note wrapping
    and the Status column scrolled off-screen on a phone. The threshold got
    its own column and Status moved next to the product name.

## 2026-11-18 — Buff Shop: Phase 2/18, Read-only catalog and first `seed_demo`

### Prompts

1. The `/implement` skill, given `buff-shop.md phase 2`.
2. Approved the brief with four adjustments: (1) safe `seed_demo` credentials:
   print passwords only in development, clearly documented dev-only
   credentials, never overwrite an existing superuser's password, refuse
   unless the seed environment is explicitly allowed, independent of
   `DEBUG`; (2) stronger idempotency: never reactivate an inactive product,
   never overwrite stock, never overwrite passwords except designated demo
   accounts; (3) image handling: validate formats, a maximum upload size, a
   safe generated filename, uploads kept apart from static assets (resizing
   can wait); (4) pagination edge-case tests: exactly 12 is one page, 13 is
   two, inactive products don't affect pagination, out-of-stock products
   stay visible, sorting is consistent between pages. Also: "for TDD phases
   this point going forward only stop at red and continue past to green when
   red has been checked over."
3. Approved the first RED test, recommending that `stock_status()` return a
   structured result with a stable identifier (`out_of_stock`, `low_stock`,
   `in_stock`) alongside the label.
4. Approved the second RED test, asking for a safeguard that the catalog
   view actually uses `Product.objects.active()` and doesn't filter on its
   own.

### Summary

- **Outcome:** the catalog at `/` lists active products sorted by name, 12
  per page, with image or placeholder, category, price and a stock badge (an
  icon plus the words). Categories are seeded by a data migration and
  editable in `/admin/`. `seed_demo` creates 5 demo accounts and 16 products
  (15 active, some low or out of stock, plus 1 inactive). 105 tests pass,
  with 100% line coverage. `ruff check` and `ruff format --check` are clean.
- **Changes:**
  - `catalog/models.py`: Category, Product (with a `stock >= 0` CHECK
    constraint), `StockStatus` and `stock_status()`, and the
    `Product.objects.active()` helper. The alt text defaults to the title.
  - `catalog/images.py`: new. A Pillow-based format check (JPEG/PNG/WebP), a
    5 MB limit, and random storage names whose extension comes from the
    detected format.
  - `catalog/migrations/0001_initial.py`, `0002_seed_categories.py`: new.
  - `catalog/views.py`, `catalog/urls.py`: `ProductListView` replaces the
    placeholder home page.
  - `catalog/admin.py`: new. Category and Product are registered, with
    product stock read-only.
  - `templates/catalog/index.html`, `templates/catalog/_stock_status.html`:
    the catalog grid, pagination and the stock badge.
  - `templates/icons/{triangle-exclamation,circle-xmark,chevron-left,chevron-right}.svg`
    and `static/img/product-placeholder.svg`: new.
  - `demo/`: a new app. `seed.py` holds the data and the rules for
    protecting existing data, and `management/commands/seed_demo.py` is the
    command.
  - `config/settings/base.py`, `dev.py`: `MEDIA_ROOT`/`MEDIA_URL`, the
    `demo` app, and `ALLOW_DEMO_SEED` (True only in dev).
    `config/urls.py` serves media in dev.
  - `pyproject.toml`, `uv.lock`: Pillow, needed by `ImageField`.
  - `tailwind/source.css`, `static/css/site.css`: `warning` colour tokens
    and a rebuild (the stylesheet was an unminified watcher build before the
    phase).
  - Tests: `catalog/tests/{factories,test_stock_status,test_active_products,test_models,test_images,test_catalog_view,test_admin}.py`
    and `demo/tests/test_seed_demo.py`.
  - Docs: `docs/{architecture,business-rules,frontend,testing,workflow}.md`
    and `CLAUDE.md`, updated with the new helpers, URLs, settings and demo
    logins. The Phase 2 acceptance criteria are ticked in the plan.
- **TDD:**
  - `test_stock_status_boundaries`: the 0, 1, 5 and 6 boundaries with
    threshold 5, and 0 and 1 with threshold 0.
  - `test_active_products_excludes_inactive`.

  Both were RED on an assertion against stubs, then GREEN.
- **Decisions:**
  - `seed_demo` lives in a new model-less `demo` app.
  - The production guard is an explicit `ALLOW_DEMO_SEED` setting, not
    `DEBUG`, and a subprocess test runs the command under the real prod
    settings.
  - Demo products are created only if missing.
  - The superuser's password is printed on later runs only while it still
    matches the demo one. This is checked read-only with `check_password`.
  - The placeholder alt text is "No photo available".
  - A page number past the end gives a 404.
  - Product stock is read-only in Django admin.
- **Deviations:**
  - The user's four adjustments (see prompt 2) were all built. Image format
    and size validation were pulled forward from Phase 13 and tested
    normally, not with TDD.
  - A separate test pins the stable `StockStatus` identifiers, as the user
    recommended. The approved TDD test was left unchanged.
  - A behavioural test swaps in a different `active()` and checks that the
    catalog shows exactly what it returns. If the view filtered products on
    its own, it would fail.
  - The user's new rule, stop only at RED in TDD, was saved as a standing
    preference.
- **Sideways:**
  - The first version of the "status is text plus icon" test split the HTML
    on `<p` and matched the icon's `<path`. It was replaced with a regex.
  - Headless Firefox couldn't take screenshots while the user's own Firefox
    was open. A separate throwaway profile was used instead.

## 2026-11-18 — README with overview, screenshots, setup and testing steps

### Prompts

1. "Go ahead and create and push a new README file keep it simple small and
   easy to understand. include a section about how to test the application
   and all the preperation steps needed, as well as a basic overview tih
   pictures of what the site is and its use case"
2. "Go ahead and add the PROMPTS.md for this entry as well"

### Summary

- **Outcome:** added a short `README.md` and pushed it to GitHub in commit
  `d6864f2`. It has four sections:
  - what the site is for, with three screenshots and a note that only
    Phase 1 (accounts) is built so far
  - one-time preparation: install git and uv, clone, `uv sync`, `migrate`,
    and an optional `createsuperuser`
  - running the site, including the first-run Tailwind download and the
    Windows WinError 4551 workaround
  - testing: `uv run pytest`, `uv run ruff check .`, and five quick browser
    checks
- **Changes:**
  - `README.md` — new, written for anyone opening the repo for the first
    time (instructor, classmates, new developers).
  - `docs/images/home.png`, `docs/images/login.png`,
    `docs/images/signup-phone.png` — screenshots of the running app, taken
    with headless Firefox at 1280 px and 360 px wide.
- **Deviations:** none. A PROMPTS.md entry wasn't written with the README,
  because the project rule is to add entries only when asked. It was added
  afterwards at the user's request.
- **Sideways:** the first screenshot attempt saved nothing. Firefox didn't
  write the relative output paths into the project, and `pkill -f` matched
  its own shell. Using absolute paths and stopping the server by its process
  ID fixed both.

## 2026-11-18 — Buff Shop: Phase 1/18, Project skeleton and email sign-up/login

### Prompts

1. `/clear`, then the `/implement` skill, given `buff-shop.md phase 1`.
2. Approval of the brief, with pasted additions and a styling request:
   - "2. Add explicit email uniqueness requirements": normalise emails in the
     custom User manager, enforce uniqueness at the database level, make the
     admin and other account-creation paths use the same normalisation, and
     test that registering `Pat@WTAMU.edu` and `pat@wtamu.edu` can't create
     two accounts.
   - "3. Clarify SQLite transaction configuration": require
     `transaction_mode = IMMEDIATE`, `timeout = 20`, short transaction
     boundaries, no network requests or email inside database transactions,
     and no `ATOMIC_REQUESTS`.
   - "Also I would like you to style this using similar theming to WTAMUs
     official colors and icons: https://www.wtamu.edu/"
3. Commit question answered: "Go ahead an create a repository called Buff
   Shop and commit and push the changes". Extra files to include:
   `prd/buff-shop.md` and `.claude/` (not `HANDOFF.md`).

### Summary

- **Outcome:** Phase 1 built. Visitors sign up (first name, last name,
  email, password, with Django's four password validators), are logged in
  straight away, and log in and out by email. "Remember me" keeps the
  session for two weeks; otherwise it ends at browser close. 49 tests pass
  with 100% line and branch coverage. `ruff check` and `ruff format --check`
  are clean. `check --deploy` passes under production settings.
- **Changes:**
  - `.gitignore`, `pyproject.toml`, `uv.lock` — git initialised on `main`;
    uv project with Django 6.1.3 and dev tools (django-tailwind-cli 4.8.2,
    pytest, pytest-django, pytest-cov, factory-boy, ruff); pytest, coverage
    and ruff config.
  - `manage.py`, `config/wsgi.py`, `config/asgi.py` — manage.py defaults to
    dev settings; wsgi/asgi default to prod.
  - `config/settings/base.py` — shared settings: SQLite with
    `transaction_mode="IMMEDIATE"`, `timeout=20`, `ATOMIC_REQUESTS=False`
    and comments on the transaction rules; custom user; the four password
    validators; login URLs; two-week session age.
  - `config/settings/dev.py` — debug, dev key, console email via
    `MAILERS`, Tailwind CLI settings (pinned to Tailwind 4.3.5).
  - `config/settings/prod.py` — secrets and hosts from environment
    variables, SSL redirect, secure cookies, HSTS, SMTP via `MAILERS`.
  - `config/urls.py` — admin, `accounts/`, and the catalog home.
  - `accounts/models.py`, `accounts/migrations/0001_initial.py` — the
    email-login `User` (no username, names required), `UserManager`, and
    `normalize_email()`, used by the manager, `clean()` and `save()`; plus a
    `Lower("email")` unique constraint in the first migration.
  - `accounts/forms.py`, `accounts/views.py`, `accounts/urls.py` — sign-up,
    email login with "Remember me" and a generic failure message, POST-only
    logout.
  - `accounts/admin.py` — Django admin for the email user, so admin-created
    users are normalised too.
  - `catalog/views.py`, `catalog/urls.py` — placeholder home at `/`
    (`catalog:index`) until Phase 2.
  - `templates/base.html`, `templates/includes/*.html`,
    `templates/accounts/*.html`, `templates/catalog/index.html`,
    `templates/icons/*.svg` — accessible base layout (skip link, landmarks,
    visible focus, 360 px), labelled form fields with linked errors and help
    text, status messages with icon and text, Font Awesome Free solid icons
    inlined.
  - `tailwind/source.css`, `static/css/site.css` — WTAMU-style theme and the
    committed built stylesheet.
  - `accounts/tests/*`, `catalog/tests/test_layout.py`,
    `config/tests/test_settings.py` — model, sign-up, login/session, admin,
    layout and settings tests (including a `check --deploy` subprocess
    test).
  - `CLAUDE.md`, `docs/architecture.md`, `docs/frontend.md`,
    `docs/testing.md`, `docs/workflow.md`, `docs/business-rules.md` —
    commands (including the Tailwind build), layout, URLs, account and
    transaction rules, research findings, theme and test layout.
  - `plans/buff-shop.md` — Phase 1 acceptance criteria ticked.
- **TDD:** skipped, as the plan recommends: the phase is setup and
  configuration on Django's built-in auth. Every acceptance criterion has
  ordinary tests.
- **Decisions:**
  - Django 6.1.3 (current). Checked in the installed source: SQLite
    `transaction_mode` exists (Django 5.1+), and django-axes 9.0.0 supports
    Django 6.1.
  - Tailwind via django-tailwind-cli, which downloads the standalone binary
    (no Node.js). The source CSS is in `tailwind/` because the package warns
    when it sits inside `static/`.
  - Emails are stored trimmed and lowercased everywhere. Sign-up logs the
    customer in with a browser-close session. Logout is POST-only.
  - Theme: maroon `#450012` and related shades, charcoal `#332c2c`, Oswald
    and Nunito Sans, all read from wtamu.edu's own stylesheets. No gold
    (none in their CSS). No WTAMU logo. Font Awesome Free 6.7.2 solid icons
    match the site's icon style, with CC BY 4.0 attribution in the footer.
    Every colour pair was checked: all pass AA, most pass AAA.
  - Light theme only, like wtamu.edu.
  - The Phase 1 home page is a placeholder `catalog:index`, so the URL
    name stays stable when Phase 2 builds the catalog.
  - `seed_demo` doesn't exist until Phase 2, so this phase adds no seed
    data.
- **Deviations:** the user added stricter email-uniqueness requirements
  (manager normalisation, database constraint, admin path, case-variant
  test) and explicit SQLite transaction rules. All were built, and the rules
  were added to the docs. The user also asked for WTAMU-style theming, which
  wasn't in the plan. Instead of "Commit only", the user asked for a new
  GitHub repository called "Buff Shop" and a push. GitHub names can't
  contain spaces, so it was created as `Buff-Shop`, private by default.
- **Sideways:**
  - The web-fetch agent couldn't read wtamu.edu's colours, because it gets
    pages as text without CSS. Downloading the site's stylesheets with curl
    and counting colour values worked instead.
  - Django 6.1 deprecates `EMAIL_BACKEND` in favour of `MAILERS`. A
    deprecation warning in the first test run caught it. The dev mail test
    also failed because the test runner swaps in an in-memory mailer; it now
    reads the dev settings module directly.
  - A scripted edit to `prod.py` used an end marker that also appeared
    earlier in the docstring. The replacement went in between every
    character and the file grew to 837 KB. The SyntaxError from the
    `check --deploy` test caught it, and the file was rewritten.
  - The first Tailwind build failed with "Cannot apply unknown utility
    class `btn`": Tailwind v4 can't `@apply` a class from
    `@layer components`. The shared classes now use `@utility`. The
    standalone binary is about 109 MB, so the first download took several
    minutes.

## 2026-11-18 — Phased implementation plan (/prd-to-plan)

### Prompts
1. `/clear`, then `/prd-to-plan @prd/buff-shop.md`
2. Pasted review of the proposed 19-phase breakdown, titled "Recommended
   changes":
   1. Phase 3: make the dashboard access-control test persistent, so it
      picks up routes added in later phases, and require an access test
      for every new dashboard endpoint.
   2. Phase 4: clarify the transaction strategy and the target database,
      since IMMEDIATE transactions are database-specific. Keep the
      conditional stock update and the constraint as independent
      safeguards.
   3. Phase 6: enforce database-level uniqueness for order numbers and
      pickup codes, generate pickup codes securely, and handle collisions.
   4. Phase 9: define handover as irreversible. No repeat confirmation and
      no stock restore through ordinary cancellation. Test repeated
      confirmation and invalid transitions.
   5. Phase 14: clarify what happens to sessions and open orders when a
      customer is disabled, and make sure the action and reason are
      audited.
   6. Phase 19: make 85% coverage an explicit minimum that doesn't replace
      dedicated tests for the critical rules.

   Followed by: "I'd explicitly add a requirement that each phase updates
   seed_demo whenever it introduces new functionality. Append all
   conversations to PROMPTS.md according to source formatting"

### Summary
- **Outcome:**
  - Wrote `plans/buff-shop.md` with 19 tracer-bullet phases covering all
    89 user stories.
  - The plan header records the durable decisions: database and
    transactions, named URLs (products by ID, orders by order number),
    models per app, uniqueness rules, access control, and statuses.
  - A "Rules for every phase" checklist was added. It requires every phase
    to update `seed_demo`, to have its new `/dashboard/` routes covered by
    the persistent access test, to give critical rules dedicated tests,
    and to pass the lint and accessibility basics.
  - All six review recommendations were folded in:
    - Phase 3: the access test discovers dashboard routes from the URL
      resolver and fails on routes it can't walk.
    - Database: SQLite is named as the target, with IMMEDIATE noted as
      SQLite-only, and the two stock safeguards are tested separately.
    - Phase 6: unique constraints, `secrets`-based codes, and a retry on
      collision.
    - Phase 9: handover is irreversible, with repeat-confirm and
      cancel-after-pickup tests.
    - Phase 14: sessions are deleted, open orders are left to staff via an
      unticked checkbox, and every action is audited.
    - Phase 19: 85% is a floor, not a substitute for the critical tests.
  - Updated the "next step" pointers in `CLAUDE.md` and
    `docs/workflow.md`.
- **Deviations:**
  - The user didn't answer Claude's three breakdown questions (19 fine
    phases vs. about 10 coarser ones, the two candidate merges, the order
    of search and product editing). Instead they sent review changes. The
    proposed 19-phase breakdown and order were kept as presented.
  - The user added the per-phase `seed_demo` requirement, which goes
    beyond the PRD's "add seed_demo early".
- **Sideways:**
  - Two review points asked about things the PRD had already decided:
    - the target database (SQLite, mandated by the brief)
    - disable behaviour (sessions deleted; staff choose about open orders
      via a checkbox)

    The plan states these explicitly rather than changing them.
  - "Handover is irreversible" conflicts slightly with the PRD's superuser
    override, which can move an order out of Picked Up, and into Cancelled
    with a stock restore. The plan keeps the override as the single,
    logged exception, because the review only ruled out *ordinary*
    cancellation.

## 2026-11-18 — CLAUDE.md with progressive disclosure, plus a skill for it

Continues the same session as the `/to-prd` entry below. That entry was
logged mid-session, so these later prompts are added here as a new entry
instead of editing it.

### Prompts
1. "Alright what I would like for you to do is to create a CLAUDE.md file
   with prorgressive disclosure with docs files placed in a docs folder.
   Information contained within this should remin succing and necessary and
   should not be overly long. Actually please create a skill in .claude
   called progressive-disclosure that accomplishes this task automatically
   as well for future projects."
2. "Go ahead and append these messages to PROMPTS.md as well"

### Summary
- **Outcome:**
  - Created the `progressive-disclosure` project skill (48 lines). It
    surveys the repo and sorts each fact into one of three places:
    `CLAUDE.md`, a topic doc in `docs/`, or a link to an existing spec.
    It then writes the files and checks the links and line counts.
  - Ran the skill's process on this project. That produced `CLAUDE.md`
    (33 lines) and five docs: `architecture.md`, `business-rules.md`,
    `frontend.md`, `testing.md` and `workflow.md`, each between 35 and 60
    lines. The docs link back to the PRD for full detail.
  - All links were verified to resolve.
- **Deviations:** No recommendations were overridden. Claude offered to
  copy the skill to `~/.claude/skills/` so it works in future projects;
  the user hasn't answered yet.
- **Sideways:**
  - The skill lives in this project's `.claude/` folder as asked, so it
    won't be available in other projects until it is copied to the
    personal skills folder.
  - The commands in `CLAUDE.md` are marked "planned" because no code
    exists yet. The Tailwind build command is left to be confirmed during
    setup.
  - No PROMPTS.md entry was added after the first prompt, because the log
    rules say entries are added only when the user asks. This entry was
    written after the user asked.

## 2026-11-18 — PRD written from HANDOFF.md (/to-prd)

### Prompts
1. `/clear`, then `/to-prd @HANDOFF.md - append this sessions messages
   including this one to PROMPTS.md according to source formatting.`

### Summary
- **Outcome:** Wrote `prd/buff-shop.md` from the decisions in
  `HANDOFF.md`, following the to-prd template: problem, solution,
  89 user stories, implementation decisions, testing decisions, out of
  scope, and further notes. No new scope was added. Updated the "State of
  the work" section of `HANDOFF.md` to name the PRD as the source of truth
  and `/prd-to-plan` as the next step; the decision list in `HANDOFF.md`
  was left in place. No code was written, and the folder is still not a
  git repository.
- **Deviations:** None. The skill says not to interview the user, so no
  questions were asked.
- **Sideways:**
  - The two interpretations flagged last session (the override reason in
    Q10 and the staff-only silencing in Q13) are still unconfirmed. They
    are listed under "Interpretations to confirm" in the PRD's Further Notes
    rather than asked about.
  - The PRD template has no "Testing Decisions" heading, but the handoff
    contained detailed testing decisions, so a section for them was added.

## 2026-11-18 — Design interview (/grill-me) for the Buff Shop app, then handoff

### Prompts
1. `/clear`, then `/grill-me` with the full client brief: the Buff Shop owner's
   quote (catalog with stock status, login-only ordering, pay at pickup,
   order history with five statuses, pickup passcode/QR, optional on-topic AI
   assistant, admin dashboard for products/prices/restock/orders/pickup
   verification/user enable-disable, analytics with revenue, order count,
   top 5, low stock under 5, and reminder messages), requirements FR-C1–C3,
   FR-A1–A2, NFR-C1–C3, NFR-A1–A2 with user stories, and the stack: Django,
   pytest, ruff, SQLite, htmx, Pillow, accessible and mobile-friendly.
2. Q1 (login identifier): "A" — email + password, custom user model.
3. Q2 (roles): "C" — `is_staff` = Admin, `is_superuser` held for later.
4. Q3 (admin surface): "C" — custom `/dashboard/`, `/admin/` superuser only.
5. Q4 (categories): "C" — Category table, edited only in `/admin/`.
6. Q5 (sizes/variants): "A" — no variants, one product = one stock count.
7. Q6 (discontinued products): "B" — soft delete with an Active switch.
8. Q7 (low-stock rule): "B" — per-product threshold, default 5.
9. Q8 (cart): "A" — database cart, no stock held until checkout.
10. Q9 (cancellation): "B - also make it to where staff can add a
    cancelation reason as well"
11. Q10 (status changes): "B - but allow an override if a mistake occurs and
    explain the reasoning"
12. Q11 (override scope, follow-up to Q10): "B" — superuser only, any status
    except out of Cancelled.
13. Q12 (pickup verification): "A" — QR code plus typed passcode fallback.
14. Q13 (staff reminders): "B - but lighter the message can be dimissied but a
    banner will be placed over the item on a staff viewpoint, for a user it
    will show low stock act soon. It will periodically re-appear and an option
    to allow users to silence banner notifications."
15. Q14 (silencing, follow-up to Q13): "B" — per-staff snooze (1 hour / end of
    day).
16. Q15 (revenue definition): "C" — Collected vs Pending revenue shown
    separately.
17. Q16 (login lockout): "A" — `django-axes`, lock by account only.
18. Q17 (disabling a customer with open orders): "C" — staff choose, with a
    "cancel these too?" checkbox.
19. Q18 (AI assistant): "C" — not built now; stretch goal.
20. Q19 (checkout steps): "A" — two steps, Cart → Confirmation.
21. Q20 (search fields): "B" — title + description, plus category filter.
22. Q21 (images): "B" — optional, placeholder, one Pillow-resized copy.
23. Q22 (email): "C" — password reset + "Ready for Pick Up" email.
24. Q23 (hosting/HTTPS): "A" — localhost only for the class demo.
25. Q24 (styling): "C" — Tailwind CSS.
26. Q25 (Tailwind build, follow-up to Q24): "A" — standalone CLI, no Node.js.
27. Q26 (safe stock deduction): "B" — conditional single-statement update +
    `stock >= 0` constraint.
28. Q27 (testing): "B" — critical-rule tests, 85% coverage, automatic
    dashboard access test.
29. Q28 (restocking): "C" — Receive Stock + Stock Adjustment + stock history
    log.
30. Q29 (order numbers): "B" — `BUF-<year>-<sequence>`.
31. Q30 (sign-up fields): "B" — first name, last name, email, password.
32. Q31 (demo data): "C" — `seed_demo` management command.
33. `/handoff` — write HANDOFF.md for a fresh agent.
34. "please append this chat log to PROMPTS.md according to source formatting"

### Summary
- **Outcome:** Design interview completed: 31 questions covering accounts,
  roles, catalog, cart/checkout, stock integrity, the order lifecycle, pickup
  verification, notifications, analytics, email, hosting, styling, testing,
  and demo data. All decisions, plus the condensed client requirements, are
  recorded in `HANDOFF.md`. No code, PRD, or plan was written; the folder is
  still not a git repository. Next step: `/to-prd`, then `/prd-to-plan`.
- **Deviations:**
  - Recommendations overridden:
    - Q7: chose per-product low-stock thresholds over a single shop-wide 5.
    - Q23: chose localhost-only over PythonAnywhere hosting. As a result,
      HTTPS is shown only by production settings and `check --deploy`, phone
      QR scanning over the LAN won't work, and emails print to the console.
    - Q24: chose Tailwind over Pico CSS. That added the Q25 build question
      and a manual accessibility checklist.
  - Recommendations extended by the user:
    - Q9: staff must give a cancellation reason.
    - Q10: added a status override for mistakes. This led to follow-up Q11.
    - Q13: redesigned reminders as a dismissible, re-appearing pop-up, a
      "Low Stock" badge on staff items, a "Low Stock — act soon" badge for
      customers, and a silence option. This led to follow-up Q14.
  - Smaller defaults that Claude stated alongside questions were accepted
    without comment and recorded as decisions. Examples: price snapshot on
    order lines, cancel restores stock, the analytics time filter, the
    password and lockout defaults.
- **Sideways:**
  - Two answers were ambiguous. In Q10, "explain the reasoning" was read as
    "the person overriding must type a reason". In Q13, "users" silencing
    banners was read as staff, and customers were given nothing to silence.
    Claude stated both interpretations and asked for correction; the user
    didn't correct them, but neither was explicitly confirmed. Worth
    re-checking when writing the PRD.
  - The `claude-api` reference was loaded for Q18 to get model names and
    prices right, then the assistant was deferred, so that lookup turned out
    not to be needed yet.
