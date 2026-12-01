# Frontend

Read when writing templates, htmx interactions, CSS, images or the QR scanner.

## Styling
- Tailwind CSS v4, built with the standalone CLI binary (no Node.js) via django-tailwind-cli. Source: `tailwind/source.css` (kept outside `static/`). Output: `static/css/site.css`. It scans `templates/`, `accounts/`, `catalog/` and `dashboard/` (`@source`): add an app there before putting classes in its Python (form widgets).
- **Commit the built `static/css/site.css`** so the app runs without a build step. Rebuild with `uv run python manage.py tailwind build`.
- **Theme: WTAMU web colours**, read from wtamu.edu's CSS: maroon `#450012` (primary), `maroon-950/800/700/600/50`, `charcoal` `#332c2c` (text, footer), `muted`, `mist`, `line`, `success`, `danger`, `warning` (Low Stock). Fonts: Oswald (`font-display`, headings and buttons, uppercase) and Nunito Sans (`font-sans`, body), from Google Fonts. No WTAMU logo is used.
- Shared classes in `source.css`: `.btn-primary`, `.btn-outline`, `.nav-link`, `.card`, `.help-text`, `.field-error`. Inputs are styled globally.
- Put `.on-maroon` on dark areas so the focus ring turns white there.
- **Icons:** Font Awesome Free 6.7.2 solid SVGs (CC BY 4.0, attributed in the footer), inlined from `templates/icons/`: `{% include "icons/user.svg" with class="h-5 w-5" %}`. They are `aria-hidden`, so always pair them with text. Add new ones from `https://cdn.jsdelivr.net/npm/@fortawesome/fontawesome-free@6.7.2/svgs/solid/<name>.svg` and add the same attributes.
- Forms: `{% include "includes/field.html" with field=form.x %}` gives a visible label, errors at `<id>_error` and help at `<id>_helptext`. Django adds `aria-describedby` and `aria-invalid`. `includes/form_errors.html` is the `role="alert"` summary.
- **Catalog search** (`templates/catalog/index.html`): a `role="search"` GET form (`#catalog-search`, labelled `q` and `category`, a Search button) that works without JS. htmx upgrades it: `hx-get` on the form, `hx-trigger="submit, input changed delay:300ms from:#id_q, change from:#id_category"`, `hx-target="#catalog-results"`, `hx-sync="this:replace"` (a newer request cancels an older one) and `hx-replace-url` (the address bar follows the search without a history entry per keystroke). `#catalog-status` (`role="status"`, outside the results) holds `catalog/_search_status.html` ("Showing 1–3 of 3 products matching “hood” in Merchandise" / "No products match …"), updated out of band by `catalog/_search_update.html`; the grid itself isn't live, so screen readers hear the count, not every card. `catalog/_results.html` is the grid, the page links (`{% querystring page=… %}` keeps `q` and `category`) and the empty states ("No products match your search." with "Clear search", or "No products are available right now."). Icon: `magnifying-glass.svg`.
- A view that answers one URL with a page or an htmx partial must send `Vary: HX-Request` (`patch_vary_headers`) and give htmx history-restore requests (`HX-History-Restore-Request`) the full page.
- Stock status: `{% include "catalog/_stock_status.html" with status=product.stock_status %}` gives an icon plus the words; style branches on `status.value`, never on the label.
- Dashboard pages extend `templates/dashboard/base.html` (side menu of `.dash-link`s with `aria-current="page"`; add each new section there) and fill `{% block dashboard_content %}`. Staff see a "Dashboard" link in the header.
- Staff product badges: `{% include "dashboard/_product_badges.html" with product=product %}`.
- **Product add/edit** (`templates/dashboard/product_form.html`, one template for both; `product` is set only when editing): a plain multipart POST form (no htmx) in four `<fieldset>` cards with legends: Details, Photo (current photo with its alt text, "Remove the current photo" checkbox, the file input, alt text), Stock ("Opening stock" when adding; on edit "In stock now: N" as text plus a "Manage stock" link), Visibility (the Active checkbox). `data-submit-once` with the button's `data-busy-label` ("Saving…"). If other errors stop a valid photo being saved, a note asks to choose it again. The product list has "Add product" (`plus.svg`) and per-row "Edit"; the stock page links "Edit product" (`pen.svg`). The "Products" menu item is `aria-current` on every `product_*` page.
- `input[type="file"]` is styled globally (`source.css`), including its "Choose file" button (`file:` variant).
- The dashboard menu's **"Orders (N)"** reads `Orders (<span id="placed-order-count">N</span><span class="sr-only"> new</span>)` ("Orders (3 new)" to a screen reader) and is `aria-current` on every `order_*` page.
- Staff orders: `templates/dashboard/order_list.html` (status filter as a `<nav>` of `.dash-link`s with counts and `aria-current`; a table like the product list, status right after the order number, via `orders/_status.html`) and `templates/dashboard/order_detail.html` (items table, then an "Update status" card: "Mark as <next>" (`.btn-primary`), "Undo: back to <previous>" (`.btn-outline`), and a "Cancel order" form with a labelled reason textarea). Each action is a plain POST form with a hidden `status` (the status shown) and redirects back with a message; no htmx. Ready orders show a note that handover needs the pickup code; Picked Up and Cancelled orders say no further changes can be made.
- **Pickup page** (`templates/dashboard/pickup.html`, menu "Pickup" with the QR icon, also a home card and a link in the Ready order note): a "Check a code" card with a labelled `code` field (help text, `autocomplete="off"`, `spellcheck="false"`, upper-case mono) posting to `dashboard:pickup` (plain POST, `hx-post` upgrades it), and `#pickup-result`, a persistent `aria-live="polite"` region that htmx swaps the inside of. `dashboard/_pickup_result.html` has one state at a time, each with an `<h2 id="pickup-result-heading" tabindex="-1">`, an icon and the state in words: the form error ("Nothing was checked."), the refusal (heading + sentence, danger border; warning border and triangle when paused), the preview (order number, customer, "2 × item" list with line totals, "Total to collect: $…", Confirm Handover posting the code in a hidden field to `dashboard:pickup_confirm` with `hx-disabled-elt`), or "Handed over" (`data-handed-over`). After each swap the region's `hx-on::after-settle` clears the code box after a handover and moves focus to the result heading if the focused button was swapped away. Without JS, a handover redirects back with a `messages` success.
- Wide staff tables sit in an `overflow-x-auto` region with `role="region"`, `tabindex="0"` and `aria-labelledby` the caption, with the key column (status) right after the name so it stays visible at 360 px.
- `templates/403.html` is the "Access denied" page.
- Messages render in `base.html` in a `role="status"` region, with an icon and a visually hidden "Success:"/"Error:"/"Warning:"/"Note:" prefix (warning uses the `warning` colours and the triangle icon).
- Header: logged-in users get "Cart (N)" (`cart_item_count`, total active units) linking to `/cart/`. Catalog cards show "Add to cart" (POST, with `next`) for logged-in users on in-stock products, nothing extra when out of stock, and "Log in to order" for visitors.
- Cart summary: **"Place Order (Pay at Pickup)"** is a normal POST form (no htmx) with the hidden one-time token and `data-submit-once`. The small script in `cart/detail.html` disables the button after the first click ("Placing your order…") and re-enables it if the page comes back from the back/forward cache. `.btn` has `disabled:` styles. A refused checkout re-renders the cart with a `role="alert"` list (`#checkout-errors`).
- Order status: `{% include "orders/_status.html" %}` (with `order` in context) gives the status in words; a cancelled order shows the ban icon and "Cancelled by customer" / "Cancelled by store: <reason>".
- "My orders" (`templates/orders/list.html`) is a table like the staff ones (status right after the order number). Customer cancel is a link to a confirmation page (`templates/orders/cancel.html`, "Yes, cancel this order" POST / "Keep my order"), not a one-click button, because a cancel can't be undone.
- The order page (`templates/orders/detail.html`) is also the confirmation: pickup code in large text, the QR `<img>` (290 px PNG shown at 232 px, `image-rendering: pixelated`, alt text with the code), and an items table with a total. Icons: `qrcode.svg`, `receipt.svg`. It also has the "Cancel order" link (only when `can_cancel`) and the status history as an `<ol id="status-history">`. Once Cancelled or Picked Up, the code and QR are replaced by a sentence saying the code no longer works.
- Layouts must work from 360 to 1920 px on current Chrome, Safari, Firefox and Edge.

## htmx
- **htmx 2.0.11**, vendored at `static/vendor/htmx/htmx-2.0.11.min.js` with its 0BSD `LICENSE`. No CDN. Loaded with `defer` and an SRI `integrity` hash in `base.html`. It came from the npm tarball, whose SHA-512 matched the registry's published `integrity`; `config/tests/test_htmx.py` pins the file's SHA-256 and version. Stay on 2.x (4.x was npm's `next` tag in Nov 2026). To upgrade: download from npm, verify, replace the file, and update the filename, SRI hash and test.
- Every htmx request sends the Django CSRF token: `<body hx-headers='{"X-CSRFToken": …}'>`. Forms also carry `{% csrf_token %}` so they work without JavaScript.
- Pattern (cart): a normal `<form method="post" action=…>` plus `hx-post`, `hx-target`, `hx-swap`. The view checks the `HX-Request` header: htmx gets a partial (status 200, even for validation errors, because htmx doesn't swap 4xx); otherwise it redirects with a `messages` message.
- Live regions: keep the `role="status"` element **in the page, outside the swapped area**, and update its inside with `hx-swap-oob="innerHTML"` so screen readers announce it (cart: `#cart-status`; header count: `#cart-count`). Give inputs stable ids so htmx keeps focus in them; if the focused element was removed, move focus to the heading (`hx-on::after-settle`).
- Cart forms use `novalidate` and no `max`, so the server's capping message, not a browser tooltip, explains the stock limit.
- Partial updates:
  - live catalog search (debounced)
  - cart quantity and totals
  - the staff notification pop-up (30 s poll)
  - pickup verification results
- Every htmx feature still works as a plain form submit without JavaScript.
- Double submit: disable the button after the first click (the server guards too).

## Accessibility (WCAG 2.2 AA)
- A visible label on every field.
- Text contrast of at least 4.5:1.
- Full keyboard use with a visible focus outline.
- Status is always shown in text, never by colour alone.
- Tap targets of at least 24 px.
- htmx-updated regions are ARIA live regions, so screen readers announce changes.

## Images
- Optional, with a placeholder when missing: `static/img/product-placeholder.svg`, `alt="No photo available"`. Product images use `product.alt_text`.
- Demo photos live in `demo/images/` (800 × 600 JPEGs, openly licensed, credited in `demo/images/CREDITS.md`). `seed_demo` copies them into `media/` under random names.
- Pillow validates real JPEG, PNG or WebP files and rejects anything over 5 MB or 40 megapixels, or damaged (`catalog/images.py`).
- One copy is stored, at most 800 px wide, re-compressed, metadata removed, under a random filename; the original is discarded (`prepare_product_image()`, through `catalog.forms.ProductImageField`). Rules in [business-rules.md](business-rules.md#product-images).
- Alt text is required and defaults to the product title.

## QR
- Generated server-side with `qrcode` 8.2 + Pillow (`orders/qr.py`), served by `orders:qr`, with the code printed above it in large text. It encodes the code as shown (`K7F-29Q`).
- Staff camera scanning (Phase 15) uses a JS library loaded **only on the verification page** (`/dashboard/pickup/`), feeding the same `code` field. It works at `localhost` on the laptop, not on a phone over the LAN (no HTTPS). The typed code is always the fallback.
