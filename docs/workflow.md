# Workflow

Read when starting a session, choosing a skill, committing, or logging a session.

## Project pipeline
1. `/grill-me` (done; decisions are in [HANDOFF.md](../HANDOFF.md))
2. `/to-prd` (done; [prd/buff-shop.md](../prd/buff-shop.md))
3. `/prd-to-plan` (done; [plans/buff-shop.md](../plans/buff-shop.md))
4. `/implement` per phase, using `/tdd` for the rules listed in [testing.md](testing.md)
5. `/handoff` at the end of a session, which refreshes `HANDOFF.md`

Other skills:
- `/research` for current library facts, before building with:
  - `django-axes` (email user, account-only locking)
  - SQLite `transaction_mode`
  - the Tailwind standalone CLI
  - a JS QR scanner
- `/prototype` to try a UI or state model.
- `/progressive-disclosure` to rebuild `CLAUDE.md` and these docs.

## Order of work
- Build the risky rules early, in thin end-to-end slices: stock deduction, transitions, pickup verification, access control.
- Add `seed_demo` early so every slice can be demonstrated.
- The AI assistant is a deferred stretch goal. Ask the user which model to use before starting it. Its constraints are in the [PRD › Out of Scope](../prd/buff-shop.md#out-of-scope).

## Demo data
- `uv run python manage.py seed_demo` (code in `demo/seed.py`). Refuses unless `ALLOW_DEMO_SEED` is True (dev settings only).
- So far it creates 6 accounts and 16 products (15 active, some low or out of stock, plus 1 inactive), each with a placeholder photo from `demo/images/`. A product it creates starts at 0 and reaches its demo stock through receive and adjust history recorded by the staff account (`DemoProduct.history`, which must add up to `stock`). Products that already existed get no history, so to see it on an older database, delete `db.sqlite3`, `migrate`, then seed. Later phases add orders in every status.
- **Demo orders** (`DEMO_ORDERS`, a list of `DemoOrder`, grouped by customer): 6 orders (3 for Sam, 3 for Jordan) through the real `place_order()`, from well-stocked products only, so every demo stock status is unchanged (those products end a few units below `DemoProduct.stock`; `demo_order_units()` says how many, leaving out cancelled orders). Each order's `moves` (`DemoMove`: status, `Actor.STAFF` or `Actor.CUSTOMER`, reason) then go through the real `change_status()`: staff moves are made by the demo staff account (Casey). Histories are multi-step: Sam's water bottle goes Preparing → Ready → back to Preparing, and Jordan's first order goes Preparing → back to Placed. Jordan's first order is handed over through the real `confirm_handover()` (`DemoMove` with `Actor.PICKUP`). They end as 2 Placed, 1 Preparing, 1 Ready for Pick Up, 1 Picked Up, 1 "Cancelled by customer" and 1 "Cancelled by store: …" (`STORE_CANCEL_REASON`, cancelled from Preparing): 7 orders, so the dashboard shows "Orders (2)". Every cancel gives its stock back. Each move into Ready sends the real Ready email, so a fresh seed prints 3 emails (2 for Sam, 1 for Jordan) in the console above its own output; a rerun sends none.
- **Demo pickup code:** Sam's Ready order (`known_code=True`) gets the fixed code **`K7F-29Q`** (type it on `/dashboard/pickup/` as staff), instead of a random one. Only when `demo_pickup_code()` allows it: `ALLOW_DEMO_SEED` and `DEBUG` both True and `DEMO_PICKUP_CODE` set (only `config/settings/dev.py`), so no single misconfigured setting enables it. Applied only when that order is created, and never if another order already has the code. The command prints which order has it, never the code. Tests run with `DEBUG` off, so their codes stay random unless a test turns it on. To see new demo orders on an older database, delete `db.sqlite3`, `migrate`, then seed. A customer gets them only with no orders and an empty cart, so reruns add none. Order numbers are printed, pickup codes never.
- **Alex's cart** (`alex@buffshop.test`): 2 × Buff Hoodie – Medium, 1 × Chemistry Lab Kit and 2 × Lab Safety Goggles ("Cart (5)"), plus a hidden line for the discontinued XS hoodie. It is filled only when Alex's cart has no lines, so a rerun never undoes demo changes, and an emptied cart is refilled.
- Photos: a product with no image (or a missing file) gets its demo photo; an existing image is never replaced. Every demo product must name an `image` and `alt_text`, and every photo must be credited in `demo/images/CREDITS.md` (a test checks both). Use only CC0, public-domain or CC BY images, at most 800 px wide.
- **Development-only logins** (public, printed by the command):

  | Role | Email | Password |
  |---|---|---|
  | superuser | `owner@buffshop.test` | `Owner-Demo-Pass-26` |
  | staff | `staff@buffshop.test` | `Staff-Demo-Pass-26` |
  | customers | `alex@`, `sam@`, `jordan@buffshop.test` | `Customer-Demo-Pass-26` |
  | disabled customer | `riley@buffshop.test` | `Customer-Demo-Pass-26` (login is refused) |

  Demo pickup code (Sam's Ready order, development only): `K7F-29Q`.
- **Lockout and password-reset demos:** use **Jordan** (`jordan@buffshop.test`, `LOCKOUT_DEMO_EMAIL`), not Alex (the cart) or Sam (the pickup order). Every run clears the login lockout of each demo account (printed as "Login lockouts cleared: …" when there was one) and resets Jordan's password to the demo one, so both demos can be repeated. Lockouts of other emails are left alone.
- **Disabled-account demo:** **Riley** (`riley@buffshop.test`, `DISABLED_DEMO_EMAIL`) has no orders and is disabled by the demo staff account through the real `disable_customer()`, so `/dashboard/customers/` shows one history row (`DISABLED_DEMO_REASON`). Every run puts each demo customer back to their demo status through `disable_customer()` / `enable_customer()` (with `REENABLED_DEMO_REASON` for an enable), so the account history records it; a customer already in their demo status is left alone, so a plain rerun writes no history and never cancels orders. To demo the "cancel open orders" box, disable **Jordan** (one Placed order) with it ticked, or **Sam** (Placed, Preparing and Ready) with it unticked.
- **Alert pop-up demo:** every run deletes the demo staff account's (`staff@buffshop.test`) `AlertState`, clearing its dismissal and snooze, so the pop-up shows "2 new orders · N low stock" straight away (printed as "…were cleared" when there was one). Nobody else's alert state is touched.
- Re-running is safe. It never duplicates, never overwrites product stock, never reactivates a product, and never changes an existing superuser (its password is shown only if it is still the demo one). Only the staff and customer demo accounts are reset to the values above.

## Git
- Git repository on branch `main` (initialised in Phase 1).
- Commit only when the user asks.

## PROMPTS.md (AI usage log)
- Add an entry **only when the user asks**. Never add one unprompted.
- The newest entry goes at the top, below the format block. Never edit or delete old entries.
- Follow the format shown in the file: Prompts (every prompt, in order) and Summary (Outcome, Deviations, Sideways).
