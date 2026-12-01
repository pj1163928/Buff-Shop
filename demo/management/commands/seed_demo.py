from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from demo.seed import (
    CART_EMAIL,
    DISABLED_DEMO_EMAIL,
    LOCKOUT_DEMO_EMAIL,
    STAFF_EMAIL,
    seed_demo,
)


class Command(BaseCommand):
    help = (
        "Create demo accounts, products, product photos, a demo cart and demo orders "
        "for the localhost demo. "
        "Safe to run twice. "
        "Refuses to run unless the settings allow it (development only)."
    )

    def handle(self, *args, **options):
        # Independent of DEBUG: only dev settings set ALLOW_DEMO_SEED = True.
        if not getattr(settings, "ALLOW_DEMO_SEED", False):
            raise CommandError(
                "seed_demo is for development only and these settings don't allow it "
                "(ALLOW_DEMO_SEED is not True). Nothing was changed."
            )

        report = seed_demo()

        self.stdout.write(
            f"Products: {report.products_created} created, "
            f"{report.products_existing} already there (left unchanged)."
        )
        self.stdout.write(
            f"Product photos: {report.images_attached} attached "
            "(an existing image is never replaced; credits in demo/images/CREDITS.md)."
        )
        self.stdout.write(
            f"Stock history: {report.stock_changes_recorded} changes recorded "
            "(only for products created by this run, so stock is never changed twice)."
        )
        if report.cart_lines_added:
            self.stdout.write(
                f"Cart: {report.cart_lines_added} lines put in {CART_EMAIL}'s cart "
                "(one is a discontinued product the cart page hides)."
            )
        else:
            self.stdout.write(f"Cart: {CART_EMAIL}'s cart already had items (left unchanged).")
        if report.orders_placed:
            # Order numbers only: pickup codes are never printed.
            self.stdout.write(
                f"Orders: {len(report.orders_placed)} orders created through checkout:"
            )
            for number, status in report.orders_placed:
                self.stdout.write(f"  {number}  {status}")
            self.stdout.write(
                "  Placed over about six weeks, so This week, This month and All time "
                "show different figures on /dashboard/analytics/."
            )
            if report.known_code_order:
                # Never the code itself: it is documented in docs/workflow.md.
                self.stdout.write(
                    f"  {report.known_code_order} uses the documented demo pickup code "
                    "(see docs/workflow.md)."
                )
        else:
            self.stdout.write(
                "Orders: none created (the demo customers already have orders "
                "or items in their cart)."
            )
        self.stdout.write("")
        self.stdout.write("Demo logins (DEVELOPMENT ONLY, these passwords are public):")
        for account, status, password_works in report.accounts:
            shown = account.password if password_works else "(not shown)"
            self.stdout.write(f"  {account.role:<9}  {account.email:<22}  {shown:<22}  {status}")
        self.stdout.write(
            f"Disabled-account demo: {DISABLED_DEMO_EMAIL} is disabled, so logging in fails "
            "with the usual error (its account history is on its dashboard customer page)."
        )
        if report.account_status_changes:
            self.stdout.write(
                "Account status changes (recorded in the account history): "
                f"{', '.join(report.account_status_changes)}."
            )
        if report.lockouts_cleared:
            self.stdout.write(f"Login lockouts cleared: {', '.join(report.lockouts_cleared)}.")
        self.stdout.write(
            f"Lockout and password-reset demos: use {LOCKOUT_DEMO_EMAIL} "
            "(running seed_demo again unlocks it and restores its demo password)."
        )
        self.stdout.write(
            f"Alert pop-up demo: {STAFF_EMAIL}'s dismissal and snooze "
            + ("were cleared" if report.alert_reset else "are clear")
            + ", so the dashboard pop-up shows new orders and low stock straight away."
        )
        self.stdout.write(self.style.SUCCESS("Demo data is ready."))
