# Manual demo checklist

Read when preparing the class demo or checking the app by hand. These are the checks the tests can't make (the PRD rules out browser automation): Phase 18's manual checklist and timed walkthrough, plus Phase 15's webcam check.

Fill in the **Result** column as you go: ✅ or ❌, the date, and a short note (browser, what went wrong). Tick the matching boxes in [plans/buff-shop.md](../plans/buff-shop.md) once a section passes.

## Before you start

1. Start from a fresh database, so every demo order exists (this deletes your local data):
   ```
   rm db.sqlite3
   uv run python manage.py migrate
   uv run python manage.py seed_demo
   ```
2. `uv run python manage.py tailwind runserver`, then open <http://localhost:8000/>.
3. Logins are in [workflow.md › Demo data](workflow.md#demo-data). Customers: `alex@` / `sam@` / `jordan@buffshop.test`, password `Customer-Demo-Pass-26`. Staff: `staff@buffshop.test` / `Staff-Demo-Pass-26`. Superuser: `owner@buffshop.test` / `Owner-Demo-Pass-26`.
4. Keep the terminal running the server in view: the emails print there.

Order numbers below are named by customer and status, because their year changes with the date of the seed.

## 1. Layout at 360 px and 1920 px

Open DevTools (F12), switch on the device toolbar (Ctrl+Shift+M), choose **Responsive** and type the width.

| # | Check | Result |
|---|---|---|
| 1.1 | At **360 px** as a visitor: the catalog, a search, and the login and sign-up pages have no sideways scrolling of the whole page; the menu is usable; product cards stack. | |
| 1.2 | At 360 px as Alex: the cart (change a quantity), an order page with its QR code, and the order history. | |
| 1.3 | At 360 px as staff: dashboard home, products, a product's stock page, orders and an order page, pickup, customers, analytics. Wide tables scroll inside their own box, not the page. | |
| 1.4 | At 360 px as the owner: the order page's override panel and the Staff pages. | |
| 1.5 | At **1920 px**: the same pages don't stretch text across the whole screen and nothing looks lost or misaligned. | |
| 1.6 | Zoom to 200% (Ctrl and +) at normal width: text still fits and nothing overlaps. | |

## 2. QR display and webcam scan

| # | Check | Result |
|---|---|---|
| 2.1 | As **Sam**, open the Ready for Pick Up order. The QR code shows with the code `K7F-29Q` printed under it. | |
| 2.2 | Show that order page on a **phone** (sign in as Sam on the phone, or photograph the laptop screen). | |
| 2.3 | On the laptop, as staff, open **Pickup** → **Start camera**. The browser asks for the camera only now. Hold the phone's QR to the webcam: the code fills in and the preview shows Sam's name and items. Don't confirm yet if you want to reuse it. | |
| 2.4 | **Stop camera**: the webcam light goes off. Leaving the page also turns it off. | |
| 2.5 | Reload, **Start camera**, and **block** the permission: a plain message says the camera was blocked, and the typed field still works. | |
| 2.6 | With no webcam (or it unplugged): a plain "no camera" message, and the typed field still works. | |
| 2.7 | Scan the QR of a **Placed** order (Sam or Jordan): it is refused as not ready, exactly like a typed code. | |

## 3. Keyboard-only order walkthrough

Put the mouse away. Use only Tab, Shift+Tab, Enter, Space and the arrow keys.

| # | Check | Result |
|---|---|---|
| 3.1 | On the first Tab, a **Skip to main content** link appears and works. | |
| 3.2 | Every focused item has a visible outline, including on the maroon header and footer. | |
| 3.3 | Log in as Jordan, search for a product, change the category, and add it to the cart. | |
| 3.4 | In the cart, change a quantity and reach **Place Order (Pay at Pickup)**. Place the order. | |
| 3.5 | On the confirmation, reach the order page and its **Cancel** action, and cancel it. | |
| 3.6 | As staff: advance an order, cancel one with a reason, type a pickup code and confirm the handover, and dismiss and snooze the alert pop-up, all without the mouse. | |
| 3.7 | Nothing traps focus. You can always Tab onwards and back. | |

## 4. Screen-reader announcements of htmx updates

Use **Orca** on Linux (Super+Alt+S toggles it), **NVDA** on Windows, or **VoiceOver** on a Mac (Cmd+F5).

| # | Check | Result |
|---|---|---|
| 4.1 | Catalog: type in the search box. After a short pause, the number of results found is read out. | |
| 4.2 | Cart: change a quantity. The new totals are read out, and so is the "capped at stock" note when you type more than the stock. | |
| 4.3 | Pickup: type a code and submit. The result (preview, "not found", "already used", …) is read out. | |
| 4.4 | Dashboard: wait up to 30 s with a new order placed in another browser. The alert pop-up ("N new orders · N low stock") is read out politely, without interrupting. | |
| 4.5 | Form errors (sign-up with a weak password, staff cancel with no reason) are read out with their field. | |

## 5. Both emails in the console

| # | Check | Result |
|---|---|---|
| 5.1 | **Ready for Pick Up:** as staff, advance Sam's **Preparing** order to Ready. The terminal prints an email to `sam@buffshop.test` with the order number, and **no pickup code** in any form. | |
| 5.2 | **Password reset:** log out, choose **Forgot your password?** and enter `jordan@buffshop.test`. The terminal prints the reset email. Open its link, set a new password, and log in with it. The same link doesn't work a second time. (Rerun `seed_demo` to restore Jordan's demo password.) | |

## 6. Timed walkthrough (under 3 minutes)

Ask someone who hasn't used the app before. Don't help them.

1. Start the timer on the home page, logged out.
2. Task: "Create an account, then order one Buff Hoodie – Medium to collect at the shop."
3. Stop the timer when the confirmation page with the pickup code appears.

| # | Tester | Time | Where they hesitated | Result (under 3:00?) |
|---|---|---|---|---|
| 6.1 | | | | |
| 6.2 | | | | |
