# Buff Shop

A Django web app for a campus shop. Customers browse the catalog and order to pay at pickup. Staff manage stock, orders, pickup handover and analytics. CIDM 4360 final project.

## Current state
- **Source of truth:** [prd/buff-shop.md](prd/buff-shop.md). **Plan:** [plans/buff-shop.md](plans/buff-shop.md) (18 phases, plus rules for every phase). All 18 phases are built (accounts; read-only catalog and first `seed_demo`; dashboard shell, the persistent access test and superuser-only `/admin/`; the safe stock helper with Receive Stock, Stock Adjustment and stock history; the per-user cart with htmx quantity updates; checkout with order numbers, pickup codes and QR confirmation; order history, the transition table with `change_status()`, status history and customer cancel; staff order management with the status filter, "Orders (N)", advance/undo and staff cancel with a required reason; the staff order history and the "Ready for Pick Up" email, sent after commit and never containing the pickup code; pickup verification by typed code at `/dashboard/pickup/`, with `confirm_handover()` the only way to Picked Up, per-staff brute-force pausing, and pickup codes kept out of URLs, logs and exception reports; django-axes lockout of an email (not IP) for 15 minutes after 5 failures, profile name editing, password change ending other sessions, and the password reset flow that ends old sessions and clears the lockout; catalog search on title and description with a category filter, live through debounced htmx and as a plain GET form; staff product add and edit, with opening stock through the stock helper, stock never written by the edit form, and uploaded photos checked, resized and stored once; staff disabling and enabling customers with a required reason and an append-only account history, ending their sessions at once, open orders cancelled only when staff tick the box, all in one transaction; a camera QR scanner on the pickup page (vendored `@zxing/browser` 0.2.1, pickup page only) that feeds the same form and server check, and a per-staff dashboard alert pop-up polled every 30 s with dismiss (signed snapshot of the counts shown), snooze for 1 hour or until midnight, and resume; staff analytics at `/dashboard/analytics/` with Collected and Pending revenue from saved prices in exact `Decimal`, orders by status, the top 5 best-sellers without cancelled orders, the low-stock list, and This week / This month / All time as half-open shop-time periods, with `seed_demo` spreading orders across dates through the real services; the superuser status override through the transition table, superuser-only with a staff-only reason, logged as an override, never out of Cancelled or into Picked Up, restoring stock once into Cancelled and giving a new pickup code when leaving Picked Up, plus superuser-only staff pages to add staff accounts and remove staff rights, logged to `accounts.staff`; the final polish: seed, coverage and `check --deploy` confirmed, an accessibility audit of every page, and `config/tests/test_critical_rules.py` tying each PRD critical rule to its test).
- **Next step:** the user runs [docs/demo-checklist.md](docs/demo-checklist.md) (manual checks and the timed walkthrough), then ticks the last Phase 15 and Phase 18 boxes in the plan. The AI assistant is an optional stretch goal (ask which model first).

## Commands
Python and packages are managed with `uv` (Django 6.1, Python 3.12+).
- `uv sync` · `uv run python manage.py migrate`
- `uv run pytest` (coverage included) · `uv run ruff check .` · `uv run ruff format .`
- `uv run python manage.py tailwind runserver`: dev server plus Tailwind watcher (first run downloads the standalone binary)
- **Tailwind build:** `uv run python manage.py tailwind build`. It builds `tailwind/source.css` into `static/css/site.css`, which is committed. Rebuild after changing classes in templates.
- `uv run python manage.py seed_demo`: demo accounts and products (dev only; logins in [docs/workflow.md](docs/workflow.md))
- `manage.py` uses `config.settings.dev`. `wsgi.py`/`asgi.py` use `config.settings.prod`.

## Always-on rules
- Every customer-facing product query goes through the shared active-products helper.
- Every stock change goes through the one safe stock helper. Never rely on `select_for_update()`, because SQLite ignores it.
- Order status changes only through the allowed-transitions table. Picked Up is reachable only through pickup verification.
- Every `/dashboard/` view and action checks the staff role on the server (`StaffRequiredMixin` first in its bases), and every new dashboard route is registered in `dashboard/tests/routes.py`. A customer requesting another user's order gets a 404.
- Never expose the pickup code in email, logs or the assistant.
- Accessibility is WCAG 2.2 AA. Status is never shown by colour alone.
- Commit only when asked. Add PROMPTS.md entries only when asked.

## Working with the user
- The user is a beginner. Explain options plainly, recommend one, and give the reason.

## Docs: read when relevant
| Read when… | File |
|---|---|
| Creating apps, models, settings or URLs, or deciding where code goes | [docs/architecture.md](docs/architecture.md) |
| Touching stock, checkout, statuses, pickup codes, accounts, alerts or analytics | [docs/business-rules.md](docs/business-rules.md) |
| Writing templates, htmx, CSS, images or the QR scanner | [docs/frontend.md](docs/frontend.md) |
| Writing or running tests, or finishing a phase | [docs/testing.md](docs/testing.md) |
| Preparing the demo or checking the app by hand | [docs/demo-checklist.md](docs/demo-checklist.md) |
| Starting a session, picking a skill, committing or logging | [docs/workflow.md](docs/workflow.md) |
