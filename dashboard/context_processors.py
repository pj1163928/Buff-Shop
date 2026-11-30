from django.utils.functional import SimpleLazyObject

from orders.models import Order


def placed_order_count(request) -> dict:
    """``placed_order_count`` for the dashboard menu's "Orders (N)": orders in Placed.

    Lazy, so the one count query runs only if a template shows it (the
    dashboard menu), at most once per request. Only active staff get it; it
    always shows, whatever the alert pop-up's snooze (Phase 15).
    """
    user = getattr(request, "user", None)
    if user is None or not (user.is_authenticated and user.is_active and user.is_staff):
        return {}
    return {"placed_order_count": SimpleLazyObject(lambda: Order.objects.placed().count())}
