from django import template

register = template.Library()


@register.inclusion_tag("dashboard/_alert_region.html", takes_context=True)
def staff_alert(context) -> dict:
    """The alert pop-up's region for the logged-in staff member, drawn with the page.

    Drawn on every dashboard page, so it works without JavaScript; htmx then
    polls it every 30 seconds. Nothing for anyone who isn't active staff.
    """
    from dashboard.views import alert_context  # the views import this app's models

    request = context.get("request")
    user = getattr(request, "user", None)
    if user is None or not (user.is_authenticated and user.is_active and user.is_staff):
        return {"show_alert_region": False}
    return {
        **alert_context(request),
        "show_alert_region": True,
        "csrf_token": context.get("csrf_token"),
    }
