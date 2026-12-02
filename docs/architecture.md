# Architecture

Read when creating apps, models, settings or URLs, or deciding where code belongs. Full detail: [PRD › Implementation Decisions](../prd/buff-shop.md#implementation-decisions).

## Stack
- Django + SQLite, htmx, Pillow (installed from Phase 2), `qrcode` 8.2 (Phase 6), `django-axes` 9.1.0 (Phase 11), `@zxing/browser` 0.2.1 (Phase 15, a vendored browser file for the camera scanner; see [frontend.md](frontend.md#qr)).
- Tooling: pytest-django, factory_boy, pytest-cov, ruff.
- Tailwind via the standalone CLI binary (no Node.js). See [frontend.md](frontend.md).

## Apps (planned split)
| App | Owns |
|---|---|
| accounts | Custom user (email login), sign-up/login, profile, password reset, lockout, disable/enable + audit log (`accounts/services.py`, `accounts/sessions.py`) |
| catalog | Category, Product, shared active-products helper, search, image processing |
| stock | The one safe stock-change helper, stock history log |
| cart | Per-user DB cart |
| orders | Order, OrderLine (name/price snapshot), order numbers, transition table, cancel, override, pickup code, QR, ready email |
| dashboard | Every staff view, behind one staff-only access check |

## Roles
- `is_staff` = shop staff ("Admin" in the brief) → `/dashboard/`.
- `is_superuser` only: status override, managing staff, Django `/admin/`. Plain staff are blocked from `/admin/`.
- **`/admin/` is superuser-only** through `config/admin.py`'s `SuperuserAdminSite` (`has_permission` needs an active superuser; its login form refuses non-superusers too). `config/apps.py`'s `SuperuserAdminConfig` replaces `django.contrib.admin` in `INSTALLED_APPS` and makes it the default `admin.site`, so `@admin.register` works as usual.
- Categories are edited only in `/admin/`.

## Data rules
- Create the custom user model **before the first migration**.
- Products are soft-deleted (`is_active`); no hard delete from the dashboard.
- Each product has its own `low_stock_threshold` (default 5).
- Order number format: `BUF-<year>-<5-digit seq>`.

## Layout
- `config/settings/{base,dev,prod}.py`, `config/urls.py` (includes each app's namespaced URLs).
- Apps: `accounts/`, `catalog/`, `stock/`, `cart/`, `orders/`, `dashboard/`, `demo/`. Tests live in `<app>/tests/`.
- `demo/` has no models: it holds `seed_demo` (`demo/seed.py` has the data and rules, the command only prints) and the demo product photos in `demo/images/`.
- Project templates in `templates/` (`base.html`, `includes/`, `icons/`, one folder per app). Tailwind source in `tailwind/source.css`.

## URLs so far
| Name | Path |
|---|---|
| `catalog:index` | `/`: the catalog (`ProductListView`), 12 per page, `?q=<words>&category=<id>&page=N`. Search and category are optional and combine; an unknown category is ignored. An htmx request (not a history restore) gets `catalog/_search_update.html`; every response has `Vary: HX-Request` |
| `accounts:signup` / `accounts:login` / `accounts:logout` (POST only) | `/accounts/signup/`, `/accounts/login/`, `/accounts/logout/`. A locked-out login gets the login page with "Try again in N minutes." (HTTP 429) |
| `accounts:profile` | `/accounts/profile/`: the logged-in user's first and last name (`ProfileView`, both required; email shown, not editable) and a link to change password. The header's "Hi, <name>" links here |
| `accounts:password_change` | `/accounts/password/change/`: current password, then the new one twice (the four validators). Keeps this session, ends every other one. Back to `accounts:profile` with a message |
| `accounts:password_reset` → `password_reset_done` → `password_reset_confirm` → `password_reset_complete` | `/accounts/password/reset/`, `…/reset/sent/`, `…/reset/<uidb64>/<token>/`, `…/reset/complete/`: Django's flow. The "sent" page is the same whether or not the email has an account. The link works once; the new password ends every session and clears the email's lockout. Linked as "Forgot your password?" on the login page |
| `cart:detail` | `/cart/`: the logged-in user's cart (`CartView`), active lines only, with line and cart totals |
| `cart:add` (POST only) | `/cart/add/<product_id>/`: add `quantity` (≥ 1) of an active product, then back to the safe `next` URL (default the catalog) |
| `cart:line` (POST only) | `/cart/lines/<product_id>/`: set a line's `quantity` (0 removes it). htmx gets `cart/_update.html`; without JS it redirects to `/cart/` with a message. 404 if the user has no line for that active product |
| `orders:place` (POST only) | `/orders/place/`: "Place Order (Pay at Pickup)". Needs the form's one-time `token`. Success → `orders:detail` with a message; a repeat of the same token → the same order with "already placed"; short items → the cart page again (200) with every short item; empty cart or bad/foreign token → back to `/cart/` with a message |
| `orders:list` | `/orders/`: the customer's order history (`OrderListView`), newest first, 10 per page: number, status (with who cancelled), date, items, total. Never shows pickup codes. Linked as "My orders" in the header |
| `orders:detail` | `/orders/<order_number>/`: the customer's own order (also the checkout confirmation): number, status, lines, total, pickup code and QR (hidden once Cancelled or Picked Up), the "Cancel order" link while Placed, and the status history (oldest first; changes by staff show as "Buff Shop"). Another user's order → 404. `never_cache` |
| `orders:cancel` (GET, POST) | `/orders/<order_number>/cancel/`: GET asks "Cancel order …?"; POST cancels through `change_status(actor=CUSTOMER)`. An order that can't be cancelled (already Cancelled, or staff have started) → back to `orders:detail` with a message saying why. Another user's order → 404 |
| `orders:qr` | `/orders/<order_number>/qr/`: PNG QR of the pickup code (`K7F-29Q`), owner only (404 otherwise), `never_cache` |
| `dashboard:home` | `/dashboard/`: staff home (`DashboardHomeView`) |
| `dashboard:product_list` | `/dashboard/products/`: every product incl. inactive, 25 per page, `?page=N`, with "Add product" and, per row, "Edit" and "Manage stock" links |
| `dashboard:product_create` (GET, POST) | `/dashboard/products/new/`: Add product (`ProductCreateView`, `ProductCreateForm`): the product fields plus "Opening stock" (0–10,000) → `create_product()`. Back to `product_list` with "Added “…”." and whether customers can see it |
| `dashboard:product_edit` (GET, POST) | `/dashboard/products/<pk>/edit/`: Edit product (`ProductUpdateView`, `ProductForm`), any product incl. inactive. Stock is shown as text with a link to `product_stock`, never a field → `update_product()`. Back to `product_list` with "Saved “…”." There is no delete |
| `dashboard:product_stock` | `/dashboard/products/<pk>/stock/`: Receive Stock and Stock Adjustment forms (GET/POST) and the product's stock history, newest first, 25 per page |
| `dashboard:order_list` | `/dashboard/orders/`: every order, newest first, 25 per page, `?status=<value>&page=N`. Filter links per status with counts ("All (N)", "Placed (N)", …); an unknown status shows all |
| `dashboard:order_detail` | `/dashboard/orders/<order_number>/`: customer (name, email), items, total, status, the actions open now, and the status history (newest first: when, change, who, reason; "Placed" last). **Never shows the pickup code** |
| `dashboard:order_advance` / `dashboard:order_undo` (POST only) | `/dashboard/orders/<order_number>/advance/` and `…/undo/`: one step forward / back. The form's hidden `status` is the status the page showed; the move is made from it only. Back to `order_detail` with a message |
| `dashboard:order_cancel` (POST only) | `/dashboard/orders/<order_number>/cancel/`: staff cancel with a required `reason` (≤ 200). A missing or long reason re-renders the order page (200) with the error; otherwise back to `order_detail` with a message |
| `dashboard:order_override` (POST only, superuser) | `/dashboard/orders/<order_number>/override/`: the superuser override (`OrderOverrideView`, `OverrideForm`: hidden `status` seen, `new_status`, required staff-only `reason`, optional `customer_message` only with Cancelled) → `change_status(actor=OVERRIDE)`. A form error re-renders the order page (200); otherwise back to `order_detail` with a message. The order page shows the "Override status" panel to the superuser only, offering just the targets the table allows (`override_targets()`) |
| `dashboard:pickup` (GET, POST) | `/dashboard/pickup/`: handover at the counter. GET: the code form. POST `code`: `check_pickup_code()`; the page (or, for htmx, `dashboard/_pickup_result.html`) shows the preview with Confirm Handover, or why the code was refused. Paused staff get 429 without JS (htmx: 200). `never_cache`, `sensitive_post_parameters("code")`. The code is never in the URL |
| `dashboard:pickup_confirm` (POST only) | `/dashboard/pickup/confirm/`: Confirm Handover, `code` posted again → `confirm_handover()`. Success: htmx gets the "Handed over" result; without JS a redirect to `dashboard:pickup` with the message. A refusal shows why (200) |
| `dashboard:customer_list` | `/dashboard/customers/`: every customer account (never staff or the superuser), by last name, 25 per page, `?q=<words>&page=N` (each word in first name, last name or email). Columns: name, email, "Active"/"Disabled" in words, open orders |
| `dashboard:customer_detail` | `/dashboard/customers/<pk>/`: one customer: email, joined, status, a "Disable account" or "Enable account" link, open orders (oldest first), the 10 newest orders, and the account history (newest first: when, action, who, reason) |
| `dashboard:customer_disable` (GET, POST) | `/dashboard/customers/<pk>/disable/`: reason (required, ≤ 200) and the customer's open orders with an unticked "Also cancel these open orders" box → `disable_customer()`. Back to `customer_detail` with a message naming any cancelled orders. A customer already disabled → back with "already disabled" |
| `dashboard:customer_enable` (GET, POST) | `/dashboard/customers/<pk>/enable/`: reason (required) → `enable_customer()`. Back to `customer_detail` |
| `dashboard:alerts` (GET only) | `/dashboard/alerts/`: the alert pop-up's 30-second htmx poll (`AlertPollView`). `?shown=<signed snapshot>` of what the page shows; unchanged → **204 No Content** (htmx swaps nothing), else `dashboard/_alert_update.html`. `never_cache` |
| `dashboard:alerts_dismiss` / `alerts_snooze` / `alerts_resume` (POST only) | `/dashboard/alerts/dismiss/` (`shown`: the signed snapshot), `…/snooze/` (`length`: `hour` or `day`), `…/resume/`. htmx gets the updated pop-up; without JS a redirect to `next` (a `/dashboard/` path on this site, else `dashboard:home`) with a message |
| `dashboard:analytics` (GET only) | `/dashboard/analytics/`: `?period=week\|month\|all` (default and anything unknown: All time). Collected and Pending revenue, order count by status, top 5 best-sellers, and the low-stock list (always "right now"). Period links like the order filter; the page says which dates the period covers. Linked as "Analytics" in the dashboard menu and on the home page |
| `dashboard:staff_list` (superuser) | `/dashboard/staff/`: every staff account, the superuser first, then by name, 25 per page, with "Remove staff rights" on plain staff only. Linked as "Staff" in the dashboard menu and on the home page, for the superuser only |
| `dashboard:staff_create` (GET, POST, superuser) | `/dashboard/staff/new/`: Add staff account (`StaffCreateView`, `StaffCreateForm`: first and last name, email, password twice) → `create_staff()`. Back to `staff_list` with a message |
| `dashboard:staff_remove` (GET, POST, superuser) | `/dashboard/staff/<pk>/remove/`: GET asks "Remove …'s staff rights?"; POST → `remove_staff()`, back to `staff_list`. The superuser's own account and other superusers are 404; an account without staff rights goes back with "has no staff rights" |
| admin | `/admin/`, superuser only |

## Catalog
- `catalog.Category` (unique name; Textbook, Merchandise and Lab Kit added by data migration `0002`). Edited only in `/admin/`.
- `catalog.Product`: title, category (PROTECT), description, price, optional image, alt text (blank defaults to the title in `save()`), stock, `low_stock_threshold` (default 5), `is_active`. A `CheckConstraint` (`catalog_product_stock_gte_0`) keeps `stock >= 0`.
- **`Product.objects.active()`** is the shared active-products helper. Every customer-facing product query starts from it.
- **`ProductQuerySet.low_stock()`** narrows to products at or below their own threshold (out of stock included), the same rule as `stock_status()`. The alert pop-up counts `Product.objects.active().low_stock()`, and the analytics low-stock list shows the same products.
- **`ProductQuerySet.search(text)`** narrows any product queryset to titles or descriptions containing every word of `text` (case-insensitive, partial, any order, each word in either field; blank returns it unchanged). Customer-facing callers chain it after `active()`: `Product.objects.active().search(q)`.
- `catalog/forms.py`: `CatalogSearchForm` (GET; `q`, a `SearchInput` cut to `MAX_SEARCH_LENGTH` (100); `category`, a `ModelChoiceField` with "All categories"). The view validates it and uses only the valid values, then shows an unbound copy with those values as `initial`, so an ignored value never shows an error.
- **`catalog.models.stock_status(stock, threshold)`** returns a `StockStatus` choice: `.value` is the stable id (`in_stock`, `low_stock`, `out_of_stock`) and `.label` is the customer wording. `product.stock_status` uses the product's own threshold.
- Images (`catalog/images.py`), rules in [business-rules.md](business-rules.md#product-images):
  - `validate_product_image(file)`: header checks only (quick): at most 5 MB (`MAX_IMAGE_BYTES`), opened only by Pillow's JPEG, PNG and WebP readers (an MPO camera JPEG counts as JPEG), at most 40 megapixels (`MAX_IMAGE_PIXELS`), Pillow's decompression-bomb warning and error both refused, a recognised but broken file refused as damaged. `ValidationError` codes: `image_too_large`, `image_wrong_format`, `image_too_many_pixels`, `image_damaged`.
  - `prepare_product_image(file)` → `ContentFile` (`photo.<ext>`): decodes the whole image (a cut-short file → `image_damaged`), applies the EXIF rotation, scales to at most `MAX_IMAGE_WIDTH` (800) wide keeping proportions, re-compresses in the same format (JPEG q82 progressive, PNG optimised, WebP q80), drops metadata (camera, GPS) but keeps the colour profile.
  - `inspect_image()` (`ImageInfo` or None; raises `TooManyPixels` / `DamagedImage`), `detect_image_format()` and `product_image_path` (random `products/<uuid>.<ext>`, extension from the detected format).
- **`catalog.forms.ProductImageField`** (a `FileField`, `accept` JPEG/PNG/WebP): `to_python()` validates, then returns the prepared copy, so `cleaned_data` never holds the original and the work happens before any transaction. Used by the dashboard product forms and by `/admin/` (`formfield_overrides`).
- **`catalog/services.py`** (rules in [business-rules.md](business-rules.md#products)):
  - **`create_product(product, *, opening_stock, user)`**: saves an unsaved product whose stock is 0 and, if `opening_stock` > 0, one `change_stock(kind=RECEIVE, reason="Opening stock")`, in one `transaction.atomic()`. `ValueError` for a saved product, stock ≠ 0, or an amount the helper refuses.
  - **`update_product(product)`**: `save(update_fields=EDITABLE_FIELDS)`, never `stock`. Deletes a replaced or removed photo after commit.
  - Both store a new photo before their transaction and delete it if the database work fails. Logger `catalog.services`.
- Admin: Category and Product are registered; product stock is read-only there, and product saves go through `create_product()` (opening stock 0) / `update_product()`.

## Stock
- `stock.StockMovement`: product (PROTECT), change, resulting stock, kind (`MovementKind`: checkout / cancel / receive / adjust), user (PROTECT), `created_at`, reason, `submission_token` (unique, nullable). `order` (PROTECT, nullable). DB constraints: change ≠ 0, unique token, and `stock_movement_order_matches_kind` (checkout and cancel rows always have an order; receive and adjust never do).
- **History is append-only.** `save()` on an existing row, `delete()`, and queryset `update()` / `bulk_update()` / `delete()` raise `ImmutableHistoryError`. Correct a count with a new adjustment. `/admin/` shows it view-only.
- **`stock.services.change_stock(product, change, *, kind, user, reason="", submission_token=None, order=None)`** is the one stock helper. `order` is required for checkout and cancel, refused for receive and adjust. See [business-rules.md](business-rules.md#stock-nfr-a2).
- Product forms: `dashboard/forms.py` `ProductForm` (edit: title, category, description, price, image, alt text, threshold 0–10,000, active; `remove_image` only when a photo is saved; `saved_title`/`saved_alt_text`/`saved_image`/`saved_image_url` hold the saved values; `photo_needs_choosing_again`) and `ProductCreateForm` (adds `opening_stock`). `ProductUpdateView` puts `saved_product` (fresh from the DB) in the context for the heading, badges and stock.
- Forms: `dashboard/forms.py` (`ReceiveStockForm`, `StockAdjustmentForm`, both carrying a one-time hidden token; prefixes `receive-` / `adjust-` and a hidden `action` field tell them apart on the one page).

## Cart
- `cart.Cart` (one per user, `OneToOneField`; `Cart.objects.for_user(user)` gets or creates it) and `cart.CartLine` (cart, product (CASCADE: a cart isn't history), quantity). DB constraints: one line per cart and product (`cart_cartline_unique_product`), quantity ≥ 1 (`cart_cartline_quantity_gte_1`).
- **The cart never changes stock** and reserves nothing. Stock moves only at checkout, through `change_stock()`.
- **`Cart.add(product, quantity=1)`** and **`Cart.set_quantity(product, quantity)`** return a `CartUpdate` (`quantity`, `capped`, `removed`, `available`). Rules are in [business-rules.md](business-rules.md#cart).
- **`CartLine.objects.for_user(user).contents()`** (a `CartContents` with `lines`, `total`, `item_count`) and **`.item_count()`** (active units, one aggregate query) both apply `CartLine.objects.active()`, which filters through `Product.objects.active()`. Use them for anything a customer sees.
- Header "Cart (N)": `cart.context_processors.cart_item_count` gives a lazy `cart_item_count` (one query, only if rendered, none for visitors). Views that already loaded the cart pass their own `cart_item_count`, which wins (`cart.views.cart_context`).
- Admin: Cart with inline lines (superuser only).

## Orders
- `orders.Order`: `order_number` (unique, `BUF-<year>-<5 digits>`), user (PROTECT), `status` (`OrderStatus`: placed / preparing / ready / picked_up / cancelled; default placed), `pickup_code` (unique, 6 characters stored without the hyphen), `placed_at`, `submission_token` (unique UUID from the Place Order form). `__str__` is the order number, never the code. `.pickup_code_display` gives `K7F-29Q`; `.total` sums the lines' snapshots.
- `orders.OrderLine`: order (CASCADE), product (PROTECT), `product_name` and `unit_price` (snapshots), quantity (≥ 1, one line per product).
- `orders.OrderNumberSequence`: one row per year; `next_number(year)` advances it inside the checkout transaction (a refused checkout gives its number back). The year is the shop's local year (`America/Chicago`).
- **`Order.objects.for_user(user)`** scopes every customer order lookup, so another user's order is a 404. `Order.objects.placed()` is the orders in Placed (the dashboard's "Orders (N)"; Phase 15's alert reuses it). `Order.objects.open()` is the orders in `OPEN_STATUSES` (Placed, Preparing, Ready for Pick Up): the customer pages and the disable cancel use it (analytics' Pending revenue uses the same statuses).
- `orders/converters.py` registers the `<order_number:…>` URL converter once; both `orders/urls.py` and `dashboard/urls.py` import it (Django refuses a second registration).
- `orders/codes.py`: `PICKUP_CODE_ALPHABET` (2–9, A–Z without I and O: 32 characters), `new_pickup_code()` (the `secrets` module), `format_pickup_code()`, `normalize_pickup_code()` (removes spaces and hyphens, upper-cases), `is_valid_pickup_code()` (6 alphabet characters), `MAX_TYPED_PICKUP_CODE_LENGTH` (20).
- DB constraint `orders_order_pickup_code_normalised` (migration `0003`, which first checks existing codes and stops, listing order numbers only, if any break the rule or clash once normalised; it never changes a code): every stored code is 6 characters, upper case, without `-`, space, 0, 1, I or O. With `unique`, one code is one order.
- **`orders.services.place_order(user, *, submission_token)`** is the only way to create an order. Returns `PlacedOrder(order, created)`; raises `CheckoutRefused` (`.short_items`: `ShortItem(product, requested, available)` with `.message`), `EmptyCart` or `StaleSubmission`. Rules in [business-rules.md](business-rules.md#checkout-fr-c2).
- `orders/qr.py`: `qr_png(text)`, a 290 px PNG (10 px modules, 4-module border).
- `orders/forms.py`: `CheckoutForm` (a hidden one-time `token`). `cart.views.cart_context()` adds a fresh one to the cart page and its htmx partial.
- `Order.cancellation_source` (`CancellationSource`: customer / store) and `cancellation_reason` (the store's reason). A DB `CheckConstraint` (`orders_order_cancellation_matches_status`): a Cancelled order always has a source; any other order has neither. `.cancellation_display` gives "Cancelled by customer" or "Cancelled by store: <reason>".
- **`orders/transitions.py`**: `Actor` (customer / staff / pickup / override) and **`TRANSITIONS`**, the single table of allowed moves and who may make each. `is_allowed(old, new, actor)` is the only way to ask. `next_step(status, actor)` / `previous_step(status, actor)` give the advance and undo targets: the neighbour in `FLOW` (Placed → Preparing → Ready → Picked Up) if the table allows it, else None (so staff never get a step to Picked Up). Rules in [business-rules.md](business-rules.md#order-status).
- `orders.OrderStatusChange`: order (PROTECT), old and new status, `changed_by` (PROTECT), `changed_at`, reason, `is_override` (True only for a superuser override). Append-only like stock history (`ImmutableHistoryError` from `stock.models`); a DB constraint refuses old = new.
- **`orders.services.change_status(order, new_status, *, actor, user, reason="", customer_message="")`** is the only way to change a status, except into Picked Up, and makes the superuser override (`actor=Actor.OVERRIDE`). Returns the `OrderStatusChange`; raises `TransitionRefused`, `StaleStatus` (a subclass, with `.current`) or `ValueError` (reason over 200 characters, a staff cancel or override with no reason, a `customer_message` other than with an override into Cancelled). A move into Ready queues the Ready email after commit; an override out of Picked Up into an open status draws a new pickup code. Rules in [business-rules.md](business-rules.md#superuser-override-phase-17).
- **Pickup verification** (`orders/services.py`): **`check_pickup_code(typed, *, user)`** → `PickupCheck` (`outcome`: `PickupOutcome`, `order`, `retry_after`; `.ok`, `.heading`, `.detail`, `.message`), never changes an order; **`confirm_handover(typed, *, user)`** → the `OrderStatusChange`, or `HandoverRefused` (`.check`); the only way to Picked Up. Both write through the private `_apply_status_change()`, shared with `change_status()`. Rate limiting: `PICKUP_FAILURE_LIMIT`, `PICKUP_FAILURE_WINDOW`. Rules in [business-rules.md](business-rules.md#pickup-code-fr-a2).
- `orders.PickupFailure`: user (CASCADE), `failed_at` (indexed, plus a `(user, failed_at)` index). One failed pickup check or confirm, never the code. Rows expire after the window and are deleted on the next check.
- `orders/emails.py`: `ready_email(order)` builds the "Ready for Pick Up" `EmailMessage` (not sent); `send_ready_email(order)` sends it, returns whether it went, and logs any failure (logger `orders.emails`) without raising. Templates: `templates/orders/emails/ready_subject.txt`, `ready_body.txt`. Rules in [business-rules.md](business-rules.md#email).
- No admin pages for orders yet.

## Dashboard
- **The one staff check** is `dashboard/access.py`: `StaffRequiredMixin` (active `is_staff`) and `SuperuserRequiredMixin` (also `is_superuser`; used by the override and staff routes), built on `UserPassesTestMixin`. Anonymous → redirect to login with `?next=`; logged-in without the role → 403 (`templates/403.html`, "Access denied").
- **Every dashboard view is class-based and puts the mixin first** in its bases, so the check runs in `dispatch()` before any handler, for every HTTP method, and before any object lookup (a customer gets 403, not 404).
- **Every new dashboard route must be registered** in `dashboard/tests/routes.py` (name, methods, sample kwargs, `superuser_only`), or the access test fails. See [testing.md](testing.md).
- Staff product queries do **not** use `active()`: staff see every product.
- "Orders (N)" in the dashboard menu: `dashboard.context_processors.placed_order_count` gives a lazy `placed_order_count` (one query, only if rendered, active staff only). `DashboardHomeView` passes its own plain number, which wins.
- **Alert pop-up (Phase 15).** `dashboard.AlertState` (the dashboard app's only model): one row per staff member (`user` is a unique `OneToOneField`, CASCADE), `snoozed_until`, `dismissed_at`, `dismissed_new_orders`, `dismissed_low_stock`. It never affects the counts, "Orders (N)" or badges. Rules in [business-rules.md](business-rules.md#stock-status-and-notifications).
  - **`dashboard/alerts.py`**: `current_counts()` → `AlertCounts(new_orders, low_stock)` (`Order.objects.placed()`, `Product.objects.active().low_stock()`); **`alert_display(counts, state, now)`** → `AlertDisplay` (`visible` / `snoozed` / `hidden`), the pure rule; **`alert_for(user)`** → `Alert` (counts, display, `snoozed_until`, `.snapshot`), also lowering the dismissed counts when the real ones fell (`follow_counts_down()`, one `Least()` UPDATE, only when needed); **`dismiss(user, shown)`**, **`snooze(user, SnoozeLength.HOUR | DAY)`** (returns the end), **`resume(user)`**; `end_of_day(now)`, `shop_timezone()` (`ZoneInfo(TIME_ZONE)`); `sign_snapshot()` / `read_snapshot()` / `shown_counts()` (`django.core.signing`, salt `SNAPSHOT_SALT`, bound to the user id). All raise `PermissionDenied` for anyone but active staff. `DISMISS_REMINDER` (15 min), `SNOOZE_HOUR`, `POLL_SECONDS` (30).
  - Views (`dashboard/views.py`): `AlertPollView`, and `AlertActionView` (POST) with `AlertDismissView`, `AlertSnoozeView`, `AlertResumeView`; `alert_context()` builds the template context; `alert_next()` / `safe_dashboard_url()` pick the page to return to (`HX-Current-URL` for htmx).
  - `{% load dashboard_alerts %}{% staff_alert %}` (`dashboard/templatetags/dashboard_alerts.py`, an inclusion tag) draws the pop-up in `templates/dashboard/base.html` on every dashboard page, active staff only.
- **Analytics (Phase 16).** **`dashboard/analytics.py`**: `Period` (`WEEK` / `MONTH` / `ALL`, labels "This week" / "This month" / "All time"), `parse_period()` (unknown → `DEFAULT_PERIOD`, All time); **`period_range(period, now=None)`** → `DateRange(start, end)` (half-open, timezone-aware, shop time; `.first_day` / `.last_day`; `in` works) or None for All time; `orders_in(range)`; **`revenue(orders)`** → `Revenue(collected, pending)`; **`status_counts(orders)`** → `StatusCount` for all five statuses; **`best_sellers(orders, limit=BEST_SELLER_LIMIT)`** → `BestSeller(rank, product, units)`; `low_stock_products()`; **`analytics_for(period, now=None)`** → `Analytics` (`period`, `placed`, `revenue`, `status_counts`, `best_sellers`, `low_stock`, `.total_orders`). `COLLECTED_STATUSES`, `PENDING_STATUSES` (= `OPEN_STATUSES`). Pure reads, no models. Rules in [business-rules.md](business-rules.md#analytics). View: `AnalyticsView` (GET only), template `dashboard/analytics.html`.
- Pickup (`dashboard/views.py`): `PickupView` and `PickupConfirmView`, both `StaffRequiredMixin` first, then `PickupResultMixin` (renders the page, or the result partial for htmx, with form errors in it too). Form: `PickupCodeForm` (`code`, required). Both are decorated `never_cache` + `sensitive_post_parameters("code")`.
- Staff order actions (`dashboard/views.py`): `OrderActionView` (POST only) is the base of `OrderAdvanceView`, `OrderUndoView` and `OrderCancelView`. It reads the status the page showed from the form (`OrderActionForm`, a hidden `status`), works out the target from that, sets `order.status` to it and calls `change_status(actor=STAFF)`, so a stale click gets `StaleStatus` ("has changed since you opened it"), never a skipped step. `StaffCancelForm` adds the required `reason`. `staff_order_context()` builds the order page's context (including `history`, newest first) for the detail view and a refused cancel.

## Accounts
- `accounts.User` (`AbstractUser` with `username = None`). `USERNAME_FIELD = "email"`, first and last name required.
- **Emails are always stored lowercased and trimmed** by `accounts.models.normalize_email()`. It is used by the manager (`create_user`, `get_by_natural_key`, so login and `createsuperuser` too), `User.clean()` (sign-up and admin forms) and `User.save()` (every other path). The database also has a `Lower("email")` unique constraint.
- Sign-up logs the new customer in, with a browser-close session. Login sets `set_expiry(0)` without "Remember me" and `SESSION_COOKIE_AGE` (two weeks) with it.
- If you call `login()` yourself, pass `backend=` explicitly: `AUTHENTICATION_BACKENDS` has two entries (axes's `AxesStandaloneBackend` first, which only refuses locked-out emails, then `ModelBackend`).
- **Lockout (`accounts/lockout.py`, settings `AXES_*` in base):** django-axes counts failed logins per email (`AXES_LOCKOUT_PARAMETERS = ["username"]`, the login form's email field). `LockoutHandler` (`AXES_HANDLER`) is axes's database handler with the lock ending at exactly 15 minutes; `lockout_username()` normalises the email; `lockout_response()` draws the login page with `lockout_message()`; `clear_lockout(email)` forgets an email's failures (password reset, `seed_demo`). Failed attempts are `axes.AccessAttempt` rows (email, IP, user agent; the password is masked). The superuser can see and delete them in `/admin/`. Rules in [business-rules.md](business-rules.md#accounts).
- **`User.objects.customers()`**: accounts that are neither staff nor the superuser, active or not. Every staff page about customers starts from it (`dashboard.views.customer_or_404()` also excludes the logged-in user), so staff and the superuser are 404 there.
- **Disabling** is Django's `is_active = False`: `ModelBackend` then refuses the user at login (the generic error) and on every request (their session resolves to anonymous), the dashboard check requires `is_active`, and password reset emails only active users.
- `accounts.AccountStatusChange`: user (PROTECT), `action` (`AccountAction`: disabled / enabled), reason (required, ≤ `MAX_ACCOUNT_REASON_LENGTH` = 200), `changed_by` (PROTECT), `changed_at`. Append-only like stock and order history (`ImmutableHistoryError`); DB constraints refuse a blank reason and a change to your own account. View-only in `/admin/`. Newest first.
- **`accounts/services.py`**: **`disable_customer(customer, *, by, reason, cancel_open_orders=False)`** → `DisabledAccount` (`change`, `cancelled_orders`, `sessions_ended`) and **`enable_customer(customer, *, by, reason)`** → the `AccountStatusChange`. Raise `ProtectedAccount` (self, staff, superuser), `AccountUnchanged` (already in that state), `AccountChangeRefused` (the base; `by` isn't active staff), `ValueError` (reason) or, from a cancel, `TransitionRefused`. Rules in [business-rules.md](business-rules.md#accounts).
- **Staff accounts (Phase 17, `accounts/services.py`):** **`create_staff(*, email, first_name, last_name, password, by)`** → the new staff `User`; **`remove_staff(member, *, by)`**. Raise `AccountChangeRefused` (`by` isn't an active superuser), `EmailInUse`, `ProtectedAccount` (self or a superuser), `NotStaff`, `ValueError` (blank details) or a password `ValidationError`. `StaffAction` (`staff_created` / `staff_removed`); logger `accounts.staff` (structured, after commit, ids only). Dashboard: `StaffCreateForm` (`SignUpForm` with its own "email in use" check; never saves), views `StaffListView`, `StaffCreateView`, `StaffRemoveView` (all `SuperuserRequiredMixin`), templates `dashboard/staff_list.html`, `staff_form.html`, `staff_remove.html`. Rules in [business-rules.md](business-rules.md#accounts).
- **`accounts/sessions.py`**: `end_sessions(user)` deletes every unexpired session logged in as `user` (decoding each, through the configured engine's `SessionStore`, so `cached_db` clears the cache too). Needs a database session engine; `accounts/checks.py` (`accounts.E001`, registered in `AccountsConfig.ready()`) refuses any other.
- Dashboard forms: `AccountReasonForm` (enable: `reason`) and `DisableCustomerForm` (adds `cancel_open_orders`, unticked). Views: `CustomerListView`, `CustomerDetailView`, and `CustomerStatusView` (GET form, POST change) with `CustomerDisableView` / `CustomerEnableView`. Templates: `dashboard/customer_list.html`, `customer_detail.html`, `customer_status_form.html`, `_account_status.html` (Active/Disabled with an icon), `_customer_orders.html`.
- Forms: `ProfileForm` (`accounts/forms.py`); `ResetPasswordForm` (`accounts/emails.py`), Django's reset form sending `LongLinkEmail`, which keeps the long reset link on one line (see [business-rules.md](business-rules.md#email)). Reset email templates: `templates/accounts/emails/password_reset_subject.txt`, `password_reset_body.txt` (links start with `SITE_URL`).

## Settings
- Base (all environments): SQLite with `OPTIONS = {"transaction_mode": "IMMEDIATE", "timeout": 20}` and `ATOMIC_REQUESTS = False`.
- **Transaction rules (IMMEDIATE takes the write lock at the start of every transaction):**
  - keep `transaction.atomic()` blocks short
  - never make network calls or send email inside one; use `transaction.on_commit()`
  - never turn on `ATOMIC_REQUESTS`
- Dev: console email via `MAILERS` (Django 6.1 deprecates `EMAIL_BACKEND`), insecure dev key, localhost hosts.
- `DEFAULT_EXCEPTION_REPORTER_FILTER` (base) = `config.error_reports.PickupCodeSafeExceptionReporterFilter`: debug pages and error emails mask the posted pickup code in every frame and hide `*PICKUP_CODE*` settings.
- `DEMO_PICKUP_CODE` (dev only, `K7F29Q`): the fixed code `seed_demo` gives Sam's Ready order, used only when `ALLOW_DEMO_SEED` and `DEBUG` are also True (`demo.seed.demo_pickup_code()`). Never define it elsewhere.
- `SITE_URL` (base: `http://localhost:8000`): the start of links in emails, which are sent outside any request. Prod reads `DJANGO_SITE_URL`, defaulting to `https://<first allowed host>`.
- `LOGGING` (base): each project app's logger (`orders`, `stock`, …) prints INFO and above to the console with a timestamp. Never log a pickup code.
- Prod: secrets from env vars (`DJANGO_SECRET_KEY`, `DJANGO_ALLOWED_HOSTS`, `DJANGO_SITE_URL`, …, listed in the `prod.py` docstring), SSL redirect, secure cookies, HSTS, SMTP via `MAILERS`. `manage.py check --deploy` passes, and a test enforces it.
- Media: `MEDIA_ROOT = media/` (gitignored, uploads only, never mixed with committed `static/`). Dev serves it through `static()` in `config/urls.py`.
- `ALLOW_DEMO_SEED`: `False` in base, `True` only in dev. `seed_demo` refuses without it (independent of `DEBUG`).
- Demo runs on localhost only.

## Research findings (Phase 1, checked in installed source, Nov 2026)
- Django 6.1.3: SQLite `OPTIONS["transaction_mode"]` accepts DEFERRED/IMMEDIATE/EXCLUSIVE (added in Django 5.1).
- Django 6.1 deprecates `EMAIL_BACKEND` and the `EMAIL_*` settings in favour of `MAILERS = {"default": {"BACKEND": ..., "OPTIONS": {...}}}`.
- django-axes 9.0.0 lists Django 6.1 support (needed in Phase 11).

## Research findings (Phase 15, camera QR scanner, npm registry and package source, Dec 2026)
- **Chosen: `@zxing/browser` 0.2.1** (MIT, released 6 Jul 2026; its `@zxing/library` 0.23.0, Apache-2.0, Apr 2026). Its `umd/zxing-browser.min.js` (441 KB) bundles the library and sets the global `ZXingBrowser`, so one file is vendored. Pure JavaScript: no WebAssembly, no CDN.
- `BrowserQRCodeReader.decodeFromConstraints(constraints, video, callback)` asks for the camera (`getUserMedia`) and resolves to controls whose `stop()` runs a finalizer that stops the media tracks and clears the video's source, so the camera light goes off. The callback runs on every frame (`result` or a not-found error).
- Not chosen: `html5-qrcode` 2.3.8 (last release Apr 2023), `qr-scanner` 1.4.2 (Nov 2022), `jsQR` 1.4.0 (Apr 2021): unmaintained. `barcode-detector` 3.2.5 (a polyfill of the W3C BarcodeDetector API over `zxing-wasm`) is well maintained but needs a ~950 KB `.wasm` file that it fetches from a CDN by default. The native `BarcodeDetector` API isn't in Chrome on Windows or Linux.
- Both tarballs' SHA-512 matched the registry's published `integrity`. Camera access needs a secure context: `https://` or `localhost`.

## Research findings (Phase 11, django-axes 9.1.0 read in installed source, Nov 2026)
- 9.1.0 is the latest release and lists Django 6.1 and Python 3.12+.
- Setup: the `axes` app, `axes.middleware.AxesMiddleware` **last** in `MIDDLEWARE`, `axes.backends.AxesStandaloneBackend` **first** in `AUTHENTICATION_BACKENDS`. Failures are recorded from Django's `user_login_failed` signal, so they include unknown emails.
- `AXES_USERNAME_FORM_FIELD` defaults to the model's `USERNAME_FIELD` (`email`), but `AuthenticationForm` posts and authenticates with `username`, so it must be set to `"username"`, or nothing is ever locked.
- `AXES_LOCKOUT_PARAMETERS = ["username"]` locks by email only. Axes's check `axes.W006` warns about it; it is silenced in `SILENCED_SYSTEM_CHECKS` because the PRD chose it (story 8), and `check --deploy --fail-level WARNING` would fail otherwise.
- Axes counts a failure while `attempt_time >= now − cool-off` (inclusive), so its lock lasted a moment past 15 minutes; `LockoutHandler` makes it strict. `AXES_RESET_COOL_OFF_ON_FAILURE_DURING_LOCKOUT` (default True) restarts the lock on every try; it is False here.
- Axes needs the request in `authenticate()`: Django's test `Client.login()` (no request) raises `AxesBackendRequestParameterRequired`. `force_login()` is unaffected.
- Axes imports `now` by name (`axes.handlers.proxy.now`, `axes.attempts.now`): a test clock must patch those as well as `django.utils.timezone.now`.
- Its log lines mask the username and IP address (`AXES_SENSITIVE_PARAMETERS`), and stored `post_data` masks the password.
- Python's email package (used by Django 6.1) sends any body with a line over 78 characters as quoted-printable, which breaks a link in the console. The reset link is about 95 characters, so `LongLinkEmail` raises the limit to RFC 5322's 998.
- django-tailwind-cli 4.8.2 downloads the Tailwind standalone binary (pinned with `TAILWIND_CLI_VERSION = "4.3.5"`) into `.django_tailwind_cli/` (gitignored). It is a dev-only dependency, installed in dev settings only.
