from django.conf import settings
from django.db import models


class AlertState(models.Model):
    """One staff member's dismissal and snooze of the dashboard alert pop-up.

    At most one row per staff member (the one-to-one field is unique in the
    database). It never affects the counts themselves: "Orders (N)" and the
    Low Stock badges always show. Rules are in ``dashboard/alerts.py``.
    """

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="alert_state"
    )
    # The pop-up stays hidden until this moment, whatever the counts.
    snoozed_until = models.DateTimeField(null=True, blank=True)
    # When the pop-up was last dismissed, and the counts the staff member saw then.
    dismissed_at = models.DateTimeField(null=True, blank=True)
    dismissed_new_orders = models.PositiveIntegerField(default=0)
    dismissed_low_stock = models.PositiveIntegerField(default=0)

    def __str__(self) -> str:
        return f"Alert state for user {self.user_id}"
