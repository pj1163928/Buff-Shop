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
- So far it creates 5 accounts and 16 products (15 active, some low or out of stock, plus 1 inactive), each with a placeholder photo from `demo/images/`. A product it creates starts at 0 and reaches its demo stock through receive and adjust history recorded by the staff account (`DemoProduct.history`, which must add up to `stock`). Products that already existed get no history, so to see it on an older database, delete `db.sqlite3`, `migrate`, then seed. Later phases add orders in every status.
- **Demo orders** (`DEMO_ORDERS`, a list of `DemoOrder`, grouped by customer): 6 orders (3 for Sam, 3 for Jordan) through the real `place_order()`, from well-stocked products only, so every demo stock status is unchanged (those products end a few units below `DemoProduct.stock`; `demo_order_units()` says how many, leaving out cancelled orders). Each order's `moves` (`DemoMove`: status, `Actor.STAFF` or `Actor.CUSTOMER`, reason) then go through the real `change_status()`: staff moves are made by the demo staff account (Casey). Histories are multi-step: Sam's water bottle goes Preparing → Ready → back to Preparing, and Jordan's first order goes Preparing → back to Placed. They end as 2 Placed, 1 Preparing, 1 Ready for Pick Up, 1 "Cancelled by customer" and 1 "Cancelled by store: …" (`STORE_CANCEL_REASON`, cancelled from Preparing), so the dashboard shows "Orders (2)". Every cancel gives its stock back. Each move into Ready sends the real Ready email, so a fresh seed prints 2 emails (for Sam) in the console above its own output; a rerun sends none. To see new demo orders on an older database, delete `db.sqlite3`, `migrate`, then seed. A customer gets them only with no orders and an empty cart, so reruns add none. Order numbers are printed, pickup codes never.
- **Alex's cart** (`alex@buffshop.test`): 2 × Buff Hoodie – Medium, 1 × Chemistry Lab Kit and 2 × Lab Safety Goggles ("Cart (5)"), plus a hidden line for the discontinued XS hoodie. It is filled only when Alex's cart has no lines, so a rerun never undoes demo changes, and an emptied cart is refilled.
- Photos: a product with no image (or a missing file) gets its demo photo; an existing image is never replaced. Every demo product must name an `image` and `alt_text`, and every photo must be credited in `demo/images/CREDITS.md` (a test checks both). Use only CC0, public-domain or CC BY images, at most 800 px wide.
- **Development-only logins** (public, printed by the command):

  | Role | Email | Password |
  |---|---|---|
  | superuser | `owner@buffshop.test` | `Owner-Demo-Pass-26` |
  | staff | `staff@buffshop.test` | `Staff-Demo-Pass-26` |
  | customers | `alex@`, `sam@`, `jordan@buffshop.test` | `Customer-Demo-Pass-26` |
- Re-running is safe. It never duplicates, never overwrites product stock, never reactivates a product, and never changes an existing superuser (its password is shown only if it is still the demo one). Only the staff and customer demo accounts are reset to the values above.

## Git
- Git repository on branch `main` (initialised in Phase 1).
- Commit only when the user asks.

## PROMPTS.md (AI usage log)
- Add an entry **only when the user asks**. Never add one unprompted.
- The newest entry goes at the top, below the format block. Never edit or delete old entries.
- Follow the format shown in the file: Prompts (every prompt, in order) and Summary (Outcome, Deviations, Sideways).
