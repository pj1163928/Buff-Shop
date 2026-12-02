# Business rules

Read when touching stock, checkout, order status, cancellation, pickup codes, account disabling, notifications or analytics. These are the rules most likely to break. Full detail: [PRD](../prd/buff-shop.md).

## Stock (NFR-A2)
- `select_for_update()` is a no-op on SQLite. Don't rely on it.
- **`stock.services.change_stock()`** does every stock change. Inside one `transaction.atomic()` (which takes SQLite's write lock at once, IMMEDIATE mode) it:
  1. refuses a reused `submission_token` (`DuplicateSubmission`);
  2. runs one conditional UPDATE, `filter(pk=…, stock__gte=-change).update(stock=F("stock") + change)`, i.e. `WHERE stock + change >= 0`, and checks exactly one row changed, else raises `InsufficientStock` (with `.available`);
  3. reads the resulting stock back and writes **exactly one** `StockMovement`. If that insert fails, the UPDATE rolls back with it. Stock never changes without history.
- Rules it enforces (`ValueError`, nothing changed): a whole number, never 0, at most `MAX_STOCK_CHANGE` (10,000) either way; receive and cancel add, checkout removes, adjust goes either way; an adjust needs a reason (trimmed, at most 200 characters). Receive notes are optional.
- It's safe inside an outer transaction: a refusal raises before anything is written, so checkout can catch `InsufficientStock` per line and carry on collecting short items.
- A DB `CheckConstraint` enforces `stock >= 0` as the second, independent safeguard.
- Callers: checkout, cancel/restore, Receive Stock (+N), Stock Adjustment (±N, reason required). The stock forms carry a one-time token, so a double click applies a change once.
- Stock history is append-only (see [architecture.md](architecture.md#stock)). `seed_demo` creates demo stock through the helper too.
- Stock is read-only on the product edit form.

## Products
- Staff add and edit products at `/dashboard/products/new/` and `…/<pk>/edit/`. **There is no delete**: unticking "Active" hides a product from the catalog, search and carts (all through `Product.objects.active()`); past orders keep their snapshot lines, and re-ticking brings it back.
- **Opening stock** on the add page goes through `change_stock()` as one receive movement ("Opening stock") inside `create_product()`'s transaction: if the movement fails, the product isn't created. 0 records no movement. `create_product()` refuses a product whose stock isn't 0.
- **The edit form never writes stock.** `update_product()` saves only `EDITABLE_FIELDS`, so a checkout or adjustment made while the form was open isn't undone (a plain `save()` would write the stock it loaded). `/admin/` saves go through the same functions.
- Alt text: blank becomes the title (`Product.save()`). On an edit, alt text still equal to the old title follows a renamed title; written alt text is kept.

### Product images
- Checked from the file's contents, never its name or browser type: Pillow may open it only with its JPEG, PNG or WebP readers. Refused, with the message at the field: over 5 MB; any other format (GIF, BMP, a renamed text file…); over 40 megapixels, or anything Pillow flags as a decompression bomb (warning or error); damaged or cut short (some only show when fully decoded).
- **One copy is stored**: at most 800 px wide, re-compressed in its own format, the right way up, metadata (incl. GPS location) removed, under a random `products/<uuid>.<ext>` name. The original is never written to storage.
- **Files and transactions:** the photo is processed while the form is validated and stored **before** the transaction (SQLite's write lock isn't held for file work). If the database save fails, the new file is deleted and the old one kept. A replaced or removed photo is deleted only **after commit** (`on_commit`, so never if an outer transaction rolls back), and only if no other product uses it. A failed delete is logged (`catalog.services`, warning) and never shown to staff: the orphaned file is harmless.
- An edit with an invalid new photo (or any other error) changes nothing: the saved photo stays and is still shown.

## Cart
- Logged-in users only; no guest cart. Stored in the DB per user, so it follows them across devices.
- **The cart never changes stock** (no reservation, no `StockMovement`). Only checkout deducts, through `change_stock()`.
- Quantities are whole numbers. Add needs ≥ 1; a line update takes ≥ 0, where **0 means remove**. Negatives are refused, never read as remove. The max is `MAX_LINE_QUANTITY` (the PositiveIntegerField limit).
- **The server caps every written quantity at current stock** (`CartUpdate.capped`) and tells the customer. If the cap is 0 (out of stock) the line is removed (`removed`). Viewing the cart changes nothing: a line above stock (stock fell later) just shows a warning.
- Concurrency: the stock read and the line write share one transaction (IMMEDIATE holds SQLite's write lock). `add()` changes the line with conditional UPDATEs on its current DB value (`quantity + n WHERE quantity <= stock - n`, else set to stock), never on a quantity loaded earlier. A simultaneous create of the same line falls back to an update (unique constraint). `cart/tests/test_concurrency.py` checks this and fails against a naive read-then-write `add()`.
- **Inactive products are dropped, not deleted:** `contents()`, `item_count()` and the header count skip them; `add()`/`set_quantity()` refuse them (`ProductUnavailable`); the views 404. The line stays, so a reactivated product reappears.

## Checkout (FR-C2)
- The cart lives in the DB per user. No stock is reserved until checkout.
- **`orders.services.place_order()`** does all of it in one `transaction.atomic()` (IMMEDIATE: SQLite's write lock from the first statement):
  1. a `submission_token` that already made an order returns that order (`created=False`); one made by another user raises `StaleSubmission`;
  2. only active cart lines are ordered (`contents()`); none → `EmptyCart`;
  3. the order gets the next number for the local year and an unused pickup code (drawn again on a collision, up to 10 draws, checked under the write lock; the unique constraint is the backstop);
  4. **every** line is tried through `change_stock(kind=CHECKOUT, order=order)`; a short line is noted (`ShortItem`) and the rest are still tried;
  5. any short line → raise `CheckoutRefused` with all of them, which rolls back the order, its number, its lines and every deduction. The cart is untouched;
  6. otherwise the ordered lines leave the cart. Hidden lines for discontinued products stay hidden (Phase 5 rule).
- Order lines snapshot the product name and unit price, and the order total is summed from them, so later price or name changes never change an order.
- Double submits are blocked twice: the button is disabled after the first click (`data-submit-once`), and the form's one-time token is unique on `Order`.
- The concurrency test (`orders/tests/test_concurrency.py`) races real threads for the last unit: exactly one order.

## Order status
- Flow: Placed → Preparing → Ready for Pick Up → Picked Up, plus Cancelled.
- **All** allowed moves live in one transition table, `orders.transitions.TRANSITIONS`, with the actor for each. Never compare statuses to decide what's allowed; ask `is_allowed()`:
  - staff forward one step
  - staff undo one step (Ready → Preparing, Preparing → Placed)
  - Ready → Picked Up **only** through pickup verification
  - customer cancels only from Placed
  - staff cancel any time before Picked Up, with a reason the customer sees
- Superuser override: any status except out of Cancelled, and never into Picked Up. Reason required. Into Cancelled restores stock. See [Superuser override](#superuser-override-phase-17).
- Every change logs who, when, old status, new status and reason.
- Every cancel restores stock. Cancelled orders are excluded from revenue and best-sellers.
- **`orders.services.change_status()`** makes every move. In one `transaction.atomic()` (IMMEDIATE: SQLite's write lock):
  1. refuses `Actor.PICKUP` (Picked Up is reached only through `confirm_handover()`, see [Pickup code](#pickup-code-fr-a2)), any move the table doesn't allow, a customer acting on someone else's order, and a "staff" user who isn't active staff (`TransitionRefused`);
  2. one conditional UPDATE, `filter(pk=…, status=<the status the caller saw>).update(…)`, checked for exactly one row, else `StaleStatus` with the current status. So two people acting at once can't both succeed, and a cancel restores stock once;
  3. writes **exactly one** `OrderStatusChange`. If it fails, the UPDATE rolls back;
  4. a move into Cancelled saves who cancelled (customer or store, plus the store's reason) in the same UPDATE, and returns every line's units through `change_stock(kind=CANCEL, order=order)`;
  5. a move into Ready for Pick Up queues the customer's Ready email with `transaction.on_commit(..., robust=True)`: sent only once the change is saved, dropped if it rolls back (see [Email](#email)).
- A customer cancel needs no reason: its history reason is always "Cancelled by customer". **A staff cancel needs a reason** (the customer sees "Cancelled by store: <reason>"): the dashboard form requires it, and `change_status()` refuses a blank one (`ValueError`) as the backstop.
- **Staff actions (Phase 8) carry the status the page showed.** Advance and undo work out their target from it (`next_step()` / `previous_step()`), and `change_status()` moves from it only, so a double click or two staff acting at once can't skip a status: the second gets "Order … has changed since you opened it". No staff button ever offers Picked Up.
- Staff order pages never show the pickup code: staff check the code the customer brings.
- The staff order page shows the full status history, newest first: when, old → new, who (name plus "customer" or "staff") and reason, ending with "Placed" at checkout.
- Customers see changes made by staff as "Buff Shop", never a staff name.

## Superuser override (Phase 17)
- **`change_status(order, new, actor=Actor.OVERRIDE, user=…, reason=…, customer_message="")`**, from the order page's "Override status" panel (`dashboard:order_override`). There is no other override path.
- **The table decides** (`Actor.OVERRIDE` rows in `TRANSITIONS`): from Placed, Preparing, Ready for Pick Up or Picked Up to any *other* of Placed, Preparing, Ready for Pick Up or Cancelled. **Nothing leaves Cancelled** (its stock is already back; reviving it would count it twice). **Nothing reaches Picked Up by override**: only pickup verification does (decided with the user in Phase 17, keeping the always-on rule). The override is the only way out of Picked Up.
- **Only an active superuser** (`_check_actor()`, as well as `SuperuserRequiredMixin` on the route): plain staff get 403, and the service refuses anyone else (`TransitionRefused`).
- **A reason is required** (trimmed, ≤ 200, `ValueError` if blank). It is **staff-only**: saved in the history row, never shown to the customer.
- **Exactly one history row, `is_override=True`**, with who, when, old, new and reason. The staff order page labels it "Override" and the person "(superuser)". Customers see the change "by Buff Shop", without the reason.
- **Into Cancelled:** the stock comes back through `change_stock(kind=CANCEL)` for every line, exactly once (from Picked Up too). The order is "Cancelled by store"; the customer sees `customer_message` after it ("Cancelled by store: …") only if one was written, never the override's reason. `customer_message` is refused (`ValueError`) for any other move or actor.
- **Out of Picked Up into an open status:** the order gets a **new unused pickup code** in the same UPDATE (drawn inside the transaction), so the code used at the counter never works again (it now gives "Not found") and the order must be verified again with the new code, which the customer sees on their order page. The handover's history row (who handed it over, when) is never changed: history is append-only. Into Cancelled, the old code stays and is refused as "Cancelled".
- **Into Ready for Pick Up** sends the Ready email, after commit, like every other move into Ready.
- **Concurrency:** the same IMMEDIATE transaction and conditional UPDATE as every status change, so two overrides at once make one change and restore stock once (`orders/tests/test_override_concurrency.py`). **No `select_for_update()`**: SQLite ignores it.

## Pickup code (FR-A2)
- Random, 6 characters, with no 0/O or 1/I (`orders.codes`, the `secrets` module). Stored as `K7F29Q`, displayed as `K7F-29Q`. Not derived from the order number. Unique among all orders, ever.
- **One code means one order.** The field is `unique`, and a DB `CheckConstraint` (`orders_order_pickup_code_normalised`) keeps every stored code normalised: 6 characters, upper case, no hyphen or space, none of 0/O/1/I. A typed code, normalised the same way, can only match exactly. If a lookup ever found two orders, it fails safe (`AMBIGUOUS`: nothing handed over, an error logged with the order numbers only).
- The QR code encodes the same code.
- **Typed codes** (`/dashboard/pickup/`): raw input over `MAX_TYPED_PICKUP_CODE_LENGTH` (20) is refused first; then spaces and hyphens are removed and it is upper-cased (`normalize_pickup_code()`); then anything not 6 alphabet characters is refused (`INVALID`) **before any order lookup**.
- **`orders.services.check_pickup_code(typed, *, user)`** never changes an order. Outcomes (`PickupOutcome`), with the exact words staff see (`PickupCheck.message`):
  - `READY`: the preview, the only state that shows the customer's name, items and "Total to collect"
  - `INVALID`: "Not a valid pickup code. Codes contain 6 characters using permitted letters and digits 2–9. The letters I and O are not used. Example: ABC-234."
  - `NOT_FOUND`: "Not found. No order has this pickup code. …"
  - `ALREADY_USED` (Picked Up): "Already used. Order BUF-… has already been picked up, …"
  - `CANCELLED`: "Cancelled. Order BUF-… was cancelled, so its pickup code no longer works."
  - `NOT_READY` (Placed, Preparing): "Not ready yet. Order BUF-… is Preparing. …"
  - `AMBIGUOUS`, `RATE_LIMITED` (below)
  - A rejection names the order at most by its number, never the customer, items or total.
- **`orders.services.confirm_handover(typed, *, user)`** is **the only way to Picked Up**. The Confirm Handover form posts the code again and it is checked again. In one transaction (IMMEDIATE): the same checks, then the conditional UPDATE "Picked Up WHERE status is Ready" and exactly one `OrderStatusChange` (Ready → Picked Up, by the staff member, reason "Pickup code checked at handover"), through the shared `_apply_status_change()` that `change_status()` also uses, so the UPDATE and the history row are saved together or not at all. **Stock is never touched.** It asks `is_allowed(READY, PICKED_UP, Actor.PICKUP)`. A refusal raises `HandoverRefused` (`.check`), after the transaction is saved so the failure still counts. A second confirm, a race lost to another staff member, or an order undone/cancelled since the preview gets the matching refusal, never an error page.
- Only active staff may check or confirm (`TransitionRefused` otherwise), on top of `StaffRequiredMixin`.
- **Picked Up is final in the normal flow:** no staff undo, no staff or customer cancel, no stock restore. Only the superuser override can leave it, and leaving into an open status gives the order a new pickup code (see [Superuser override](#superuser-override-phase-17)).
- **Brute-force protection:** `PICKUP_FAILURE_LIMIT` (10) failed checks or confirms by one staff member within `PICKUP_FAILURE_WINDOW` (15 minutes) pause that staff member's checks and confirms, **even for a correct code**, with nothing looked up (`RATE_LIMITED`: "Too many codes that didn't work. … paused for you for N more minutes."). Every non-Ready result counts, malformed input included; a blank field is a form error and doesn't. Paused attempts aren't counted, so the pause always ends once enough failures are 15 minutes old. Failures are `orders.PickupFailure` rows (staff member and time only, never the code); expired rows are deleted on every check. The count and the new failure are one IMMEDIATE transaction, so simultaneous requests can't get past the limit together. Reaching the limit logs one warning (staff user id only). Without JavaScript a paused request gets HTTP 429.
- **Camera scanning (Phase 15)** only fills the same `code` field and submits the same form (`static/js/pickup-scanner.js`), so a scanned code goes through `check_pickup_code()` exactly like a typed one: it can't skip the Ready check, the rate limit or the confirm step. The QR code holds the code as shown (`K7F-29Q`). After one read the scanner ignores further reads and stops the camera until that check has answered, so one scan submits once.
- **Never** put the code in email, logs, URLs or the AI assistant. Messages and `__str__` use the order number. `seed_demo` doesn't print codes. Pages showing it are `never_cache`.

### Keeping pickup codes private (also in production)
In the app:
- Codes are only ever **POSTed** (check and confirm), never in a URL or query string, so they never reach the server's request log, browser history or a `Referer` header. Redirects never carry them.
- The pickup views are `never_cache` and `sensitive_post_parameters("code")`; the service functions are `sensitive_variables`. **`config.error_reports.PickupCodeSafeExceptionReporterFilter`** (`DEFAULT_EXCEPTION_REPORTER_FILTER`) also masks, in every traceback frame, any value containing the posted code (Django's own frames included), and hides any `*PICKUP_CODE*` setting.
- The app logs no request bodies. Log lines name order numbers and staff ids only. `PickupFailure` stores no code. There is no analytics or tracking script.

Operational requirements for anyone deploying it (the app can't enforce these):
- **Reverse proxy / load balancer:** don't enable request-body logging (nginx `$request_body`, Apache `mod_dumpio`/`mod_security` audit logs, cloud WAF full-request logging), or exclude `POST /dashboard/pickup/` and `/dashboard/pickup/confirm/`. Don't mirror or replay request bodies to other services.
- **Monitoring / APM** (New Relic, Datadog, Elastic APM, OpenTelemetry): turn off request-body or form-parameter capture, or add `code` to the scrubbed fields.
- **External exception reporting** (Sentry, Rollbar, Bugsnag): they don't use Django's reporter filter. Keep `send_default_pii=False`, turn off request-body and local-variable capture (Sentry: `max_request_body_size="never"`, `include_local_variables=False`), or scrub `code` and any 6-character code in a `before_send` hook.
- **Session replay / front-end analytics:** none is installed; if one is ever added, mask the pickup page's input and result region.
- **Admin emails** (`ADMINS`) use the project filter above, so they are covered.
- `DEMO_PICKUP_CODE` must exist only in `config/settings/dev.py` (a test checks production can't enable it).

## Accounts
- **Lockout** (django-axes, `accounts/lockout.py`): 5 failed logins for one email lock **that email** for 15 minutes, from any browser or IP address. Other emails from the same IP are unaffected (campus networks share addresses). The 5th failure already shows the lockout.
  - The email is counted lowercased and trimmed, so `PAT@x.edu` and `pat@x.edu` share one count. A blank email isn't counted (the form refuses it first).
  - **Unknown emails are counted and locked exactly like real ones**, and the lockout page is identical, so it never reveals whether an account exists.
  - While locked, even the right password is refused: the login page with "Too many failed login attempts, so logging in with this email is paused. Try again in N minutes." (HTTP 429), N rounded up, "15 minutes" at the moment of locking.
  - The lock is a fixed 15 minutes from the 5th failure and ends at exactly 15:00. Tries while locked aren't counted and don't restart it.
  - A successful login clears the count. A completed password reset clears the lock. The superuser can clear one in `/admin/` (Axes › Access attempts).
  - Logs never show the email or password (axes masks them).
- Login errors are generic, so they don't reveal whether an email exists.
- **Profile:** customers edit their first and last name (both required; spaces alone don't count). Email isn't editable there.
- **Password change:** the four default validators. The session that made the change stays logged in (`update_session_auth_hash`); every other session for the user ends on its next request (Django's session-hash check).
- **Password reset:** Django's flow. The "check your email" page is the same whether or not the email has an account, and only active users with a usable password get an email. The link works once (its token depends on the password hash). Setting the new password ends every existing session (session-hash check), doesn't log the user in, and clears that email's lockout. A failed send is logged with the user id only, and the page is unchanged.
- **Disable ≠ lockout.** Disabling (`accounts.services.disable_customer()`) sets `is_active = False`. From then on Django refuses the user at login (the same generic error as a wrong password, so it reveals nothing) and treats any session of theirs as logged out. Password reset sends them nothing.
- Staff can disable or enable **customers only**, with a required reason (≤ 200 characters). Never their own account, other staff or the superuser: the pages are 404 for them (`User.objects.customers()`), the service raises `ProtectedAccount`, and its conditional UPDATE re-reads the role from the database. The superuser manages staff (Phase 17).
- **One transaction, all or nothing:** the conditional UPDATE of `is_active` (so a double click or two staff at once record one change), one `AccountStatusChange` row (who, when, action, reason), any order cancels, and the deletion of every session the customer is logged in with. If any step fails (the audit insert, a cancel, the session deletion), the account is left exactly as it was.
- **Open orders** (Placed, Preparing, Ready for Pick Up) are **not** cancelled unless staff tick "Also cancel these open orders" on the disable page (unticked by default). Ticked, every order open at that moment is cancelled through `change_status(actor=STAFF)` with the disable reason: the customer sees "Cancelled by store: <reason>", stock is restored and order history written. Picked Up and Cancelled orders are never touched. Enabling again doesn't revive cancelled orders.
- The account history (`AccountStatusChange`) is append-only, its user and staff member are PROTECT (neither account can be deleted while it has history), and it is shown on the customer's dashboard page and view-only in `/admin/`.
- **Staff accounts (Phase 17, the superuser only):** `accounts.services.create_staff()` and `remove_staff()`, from `/dashboard/staff/`.
  - Both refuse anyone but an **active superuser** (`AccountChangeRefused`), on top of `SuperuserRequiredMixin` on every staff route.
  - **Adding** makes a **new** account only: active, `is_staff`, never `is_superuser`, with the four password validators. An email any account already has (any case or spacing) is refused (`EmailInUse`): an existing customer's account is never changed or taken over. Giving staff rights back to an existing account is done in `/admin/`.
  - **Removing** sets `is_staff = False` with a conditional UPDATE that re-reads the roles from the database: never the superuser's own rights, never another superuser's (`ProtectedAccount`), and a double click removes once (`NotStaff`). The account stays active as a customer account; its orders and its history as staff (status changes, stock movements, account changes) are all kept. The dashboard refuses it from its next request (the role is read on every request), so its sessions don't need ending.
  - **Audit:** no table. Each change logs one structured INFO line to `accounts.staff` **after commit** (`transaction.on_commit`, so never for a rolled-back change): `staff_management action=staff_created|staff_removed actor_id=… target_id=… at=<ISO time>`, with the same fields in the record's `extra`. Ids only: never an email, a name or a password.
  - Every change is a POST with CSRF; the GET pages only show the form or the "Remove staff rights?" question.
- Sessions must be database-backed (`db` or `cached_db`) so a customer's can be found; the `accounts.E001` system check refuses any other `SESSION_ENGINE`.

## Stock status and notifications
- Status: 0 → Out of Stock; ≤ threshold → "Low Stock — act soon"; above → In Stock. Always use `catalog.models.stock_status()` / `product.stock_status`; never re-implement the comparison.
- Customer-facing product queries start from `Product.objects.active()`.
- **Search:** case-insensitive partial match; every typed word must appear in the title or the description (in any order). It combines with an optional category, keeps the name sort and 12 per page, and includes out-of-stock products. Always `Product.objects.active().search(q)`. SQLite ignores case for ASCII letters only (`é` won't match `É`).
- Staff badges (dashboard product list, `templates/dashboard/_product_badges.html`) use three separate categories: **Out of Stock** (0), **Low Stock** (1 to threshold), **In Stock** (above), plus **Inactive**. Branch on `stock_status.value`.
- **Out of Stock counts toward the low-stock total** (stock ≤ threshold) for the alert pop-up and the analytics low-stock list, but stays its own status category in every display.
- **Staff alert pop-up** (`dashboard/alerts.py`, Phase 15), at the top of every dashboard page, refreshed by an htmx poll every 30 s: "Needs attention: 3 new orders · 2 low stock". New orders = orders in Placed (`Order.objects.placed()`); low stock = active products at or below their own threshold, out of stock included (`Product.objects.active().low_stock()`). A zero count is left out.
- **`alert_display()` decides, in this order** (tested with a controllable clock in `dashboard/tests/test_alert_rules.py`):
  1. **Snoozed** (`now < snoozed_until`): only a quiet line, "Alerts snoozed until 4:15 PM." / "…until midnight.", with **Resume alerts**. **A snooze wins over rising counts** until it ends.
  2. **Nothing to report** (both counts 0): hidden.
  3. **Dismissed**: hidden until **either count rises above the counts dismissed**, at once, or until **15 minutes** after the dismissal (shown at exactly 15:00) if there is still something to report.
  4. Otherwise shown.
- **Dismiss records the counts the staff member saw**, taken from a **signed snapshot** of the pop-up in the page (`django.core.signing`, bound to their user id), never a fresh count. So an order that arrives between the last poll and the click still brings it straight back. A missing, edited or someone else's snapshot is refused ("The alert had changed, so it wasn't dismissed. …") and nothing is saved.
- **Dismissed counts follow the real counts down**: dismissed at 3 orders, one prepared (2), a new one arrives (3) → shown, because something new happened. `alert_for()` lowers them in one conditional `Least()` UPDATE, only when a count has fallen (a plain poll writes nothing).
- **Snooze** (`snooze()`): 1 hour, or **until the end of the day = the next midnight in America/Chicago** (`end_of_day()`, built from the local date with `zoneinfo`, so right on clock-change days). A snooze clears any dismissal, so when it ends the pop-up shows if there is still something to report. **Resume** (`resume()`) ends a snooze at once.
- **Per staff member:** one `AlertState` row each (a unique one-to-one; the row is created on the first button press). One staff member's choice never changes another's. Writes are single `update_or_create()` / conditional UPDATEs, which SQLite's IMMEDIATE transactions apply one after the other, so simultaneous presses from two tabs make one row and no error (`dashboard/tests/test_alert_concurrency.py`). Only active staff have alert state (`PermissionDenied` otherwise).
- **The pop-up never changes anything else:** the "Low Stock" badges and the "Orders (N)" menu count always show the real numbers, whatever the dismissal or snooze.

## Analytics
`/dashboard/analytics/`, staff (`dashboard/analytics.py`, Phase 16).
- **Revenue**, from each order line's **saved** unit price × quantity, never the product's current price:
  - **Collected** = Picked Up orders. **Pending** = Placed, Preparing and Ready for Pick Up orders. **Cancelled orders count in neither.**
  - Added up in Python as `Decimal`, never in SQL: SQLite would add decimals up as floating point.
- **Orders:** the total (cancelled included) and the count for each of the five statuses, zeros shown.
- **Top 5 best-sellers:** by **units sold**, not revenue, across orders that aren't Cancelled (Picked Up included). Ties by the product's **current** title (A–Z). At most 5. Inactive products with sales are included and labelled "Inactive". Units are whole numbers, so the SQL `SUM` is exact.
- **Low stock:** active products at or below their own threshold, out of stock included (`Product.objects.active().low_stock()`, the alert pop-up's count), lowest stock first, then by title. Always **right now**: the period doesn't apply.
- **Periods** (revenue, orders and best-sellers, by the order's `placed_at`): **This week** (Monday 00:00 to the next Monday 00:00), **This month** (the 1st at 00:00 to the next 1st), **All time** (the default; any unknown `?period=` too). Boundaries are timezone-aware midnights in shop time (America/Chicago, built with `zoneinfo`, so right across clock changes), and every period is half-open: **`start <= placed_at < next_start`**. A moment late on Sunday in Chicago that is already Monday in UTC still belongs to the old week.
- Figures are text and tables; nothing is shown by colour alone.

## Email
- **Password reset email** (`accounts/emails.py`, templates in `templates/accounts/emails/`): greeting, the email it's for, the one-time link (`SITE_URL` + `accounts:password_reset_confirm`), and "ignore this if you didn't ask". Sent as `LongLinkEmail`, so the link (longer than 78 characters) stays on one line instead of becoming quoted-printable.
- Password reset (Phase 11), plus a "Ready for Pick Up" email that has the order number and never the code.
- **Ready email (`orders/emails.py`):** sent by `change_status()` on **every** move into Ready, whoever makes it (a superuser override included) (a Ready → Preparing → Ready bounce simply sends it again). No other move sends anything. Plain text: greeting, order number, items, total to pay, and a link to the order page (`SITE_URL` + `orders:detail`) where the signed-in customer sees the code. The templates (`templates/orders/emails/ready_*.txt`) get only those values, **never the order**, so they can't reach the code. Keep body lines under 78 characters, or the console shows quoted-printable.
- A failed send (any exception, building or sending) is caught in `send_ready_email()` and logged by `orders.emails` as "Couldn't send the Ready for Pick Up email for order BUF-…", with the traceback, never the code. The order stays Ready and staff see the normal success message.
- Send after the commit (`transaction.on_commit()`), never inside a transaction: IMMEDIATE transactions hold SQLite's write lock.
