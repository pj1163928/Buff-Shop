from datetime import time as datetime_time
from urllib.parse import urlsplit

from django.contrib import messages
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from django.db.models import Count, Q, Sum
from django.http import HttpResponse, HttpResponseBadRequest
from django.shortcuts import get_object_or_404, redirect
from django.template.defaultfilters import pluralize
from django.template.response import TemplateResponse
from django.urls import reverse
from django.utils.dateformat import format as date_format
from django.utils.decorators import method_decorator
from django.utils.http import url_has_allowed_host_and_scheme
from django.views import View
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters
from django.views.generic import (
    CreateView,
    DetailView,
    FormView,
    ListView,
    TemplateView,
    UpdateView,
)

from accounts.models import User
from accounts.services import (
    AccountChangeRefused,
    AccountUnchanged,
    EmailInUse,
    NotStaff,
    create_staff,
    disable_customer,
    enable_customer,
    remove_staff,
)
from catalog.models import Product
from catalog.services import create_product, update_product
from orders.models import OPEN_STATUSES, Order, OrderStatus
from orders.services import (
    HandoverRefused,
    PickupOutcome,
    StaleStatus,
    TransitionRefused,
    change_status,
    check_pickup_code,
    confirm_handover,
)
from orders.transitions import Actor, is_allowed, next_step, previous_step
from stock.services import DuplicateSubmission, InsufficientStock, change_stock

from . import alerts, analytics
from .access import StaffRequiredMixin, SuperuserRequiredMixin
from .forms import (
    EMAIL_IN_USE,
    STOCK_FORMS,
    AccountReasonForm,
    DisableCustomerForm,
    OrderActionForm,
    OverrideForm,
    PickupCodeForm,
    ProductCreateForm,
    ProductForm,
    ReceiveStockForm,
    StaffCancelForm,
    StaffCreateForm,
    StockAdjustmentForm,
)


class DashboardHomeView(StaffRequiredMixin, TemplateView):
    """The staff dashboard home at ``/dashboard/``."""

    template_name = "dashboard/home.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        # A plain number (the menu's lazy one can't be pluralized); it wins over
        # the context processor's, so the menu shows the same count, one query.
        context["placed_order_count"] = Order.objects.placed().count()
        return context


class ProductListView(StaffRequiredMixin, ListView):
    """Every product for staff, active or not, sorted by name, 25 per page."""

    template_name = "dashboard/product_list.html"
    context_object_name = "products"
    paginate_by = 25

    def get_queryset(self):
        # Staff see every product, so this deliberately does not use active().
        return Product.objects.select_related("category").order_by("title", "pk")


def visibility(product: Product) -> str:
    """Whether customers can see ``product``, for the message after saving it."""
    if product.is_active:
        return "Customers can see it in the catalog."
    return "It is inactive, so customers can't see or order it."


class ProductCreateView(StaffRequiredMixin, CreateView):
    """Add a product. Its opening stock is recorded through the stock helper
    (``create_product()``), never written to the stock field.
    """

    form_class = ProductCreateForm
    template_name = "dashboard/product_form.html"
    # CreateView also accepts PUT; this page is a plain HTML form.
    http_method_names = ["get", "post", "head", "options"]

    def form_valid(self, form):
        product = create_product(
            form.save(commit=False),
            opening_stock=form.cleaned_data["opening_stock"],
            user=self.request.user,
        )
        messages.success(self.request, f"Added “{product.title}”. {visibility(product)}")
        return redirect("dashboard:product_list")


class ProductUpdateView(StaffRequiredMixin, UpdateView):
    """Edit a product. Stock is shown, never edited, here: ``update_product()``
    saves the form's fields only, so it can't undo a stock change made meanwhile.
    """

    form_class = ProductForm
    template_name = "dashboard/product_form.html"
    context_object_name = "product"
    http_method_names = ["get", "post", "head", "options"]

    def get_queryset(self):
        # Staff see every product, active or not.
        return Product.objects.select_related("category")

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        # A form with errors has already copied its values onto self.object, so
        # the heading, badges and stock come from the saved row instead.
        context["saved_product"] = self.get_queryset().get(pk=self.object.pk)
        return context

    def form_valid(self, form):
        product = update_product(form.save(commit=False))
        messages.success(self.request, f"Saved “{product.title}”. {visibility(product)}")
        return redirect("dashboard:product_list")


class ProductStockView(StaffRequiredMixin, TemplateView):
    """One product's stock page: Receive Stock, Stock Adjustment and the full history.

    Both forms post here, told apart by their ``action`` field. Every change
    goes through ``change_stock()``. A success redirects back here, so
    refreshing the page never posts the form again.
    """

    template_name = "dashboard/product_stock.html"
    history_per_page = 25

    def get_product(self) -> Product:
        # Staff see every product, active or not.
        return get_object_or_404(Product.objects.select_related("category"), pk=self.kwargs["pk"])

    def get(self, request, *args, **kwargs):
        self.product = self.get_product()
        return super().get(request, *args, **kwargs)

    def post(self, request, *args, **kwargs):
        self.product = self.get_product()
        form_class = STOCK_FORMS.get(request.POST.get("action", ""))
        if form_class is None:
            return HttpResponseBadRequest("Unknown stock action.")

        form = form_class(request.POST)
        if form.is_valid():
            try:
                change_stock(
                    self.product,
                    form.cleaned_data["amount"],
                    kind=form.kind,
                    user=request.user,
                    reason=form.cleaned_data["reason"],
                    submission_token=form.cleaned_data["token"],
                )
            except InsufficientStock as refused:
                form.add_error(
                    "amount",
                    f"That would take stock below zero: there are only "
                    f"{refused.available} in stock.",
                )
            except DuplicateSubmission:
                messages.info(
                    request, "That change was already recorded, so it wasn't applied again."
                )
                return redirect(request.path)
            else:
                messages.success(request, self.success_message(form))
                return redirect(request.path)

        return self.render_to_response(self.get_context_data(**{f"{form.action}_form": form}))

    def success_message(self, form) -> str:
        amount = form.cleaned_data["amount"]
        units = f"{abs(amount)} unit{'s' if abs(amount) != 1 else ''}"
        if form.action == "receive":
            done = f"Received {units}"
        else:
            done = f"Adjusted stock by {amount:+d} ({units} {'added' if amount > 0 else 'removed'})"
        return f"{done} for {self.product.title}. Stock is now {self.product.stock}."

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.setdefault("receive_form", ReceiveStockForm())
        context.setdefault("adjust_form", StockAdjustmentForm())
        history = self.product.stock_movements.select_related("user")
        context["product"] = self.product
        context["history"] = Paginator(history, self.history_per_page).get_page(
            self.request.GET.get("page")
        )
        return context


# --- Orders ------------------------------------------------------------------------

ORDER_PAGE_OUT_OF_DATE = (
    "This page was out of date, so nothing was changed. Check the order and try again."
)


class OrderListView(StaffRequiredMixin, ListView):
    """Every order, newest first, 25 per page, filtered by ``?status=`` if given.

    Above the table, one link per status with its count. An unknown status
    shows every order.
    """

    template_name = "dashboard/order_list.html"
    context_object_name = "orders"
    paginate_by = 25

    def get_status(self) -> OrderStatus | None:
        value = self.request.GET.get("status", "")
        return OrderStatus(value) if value in OrderStatus.values else None

    def get_queryset(self):
        orders = (
            Order.objects.select_related("user")
            .prefetch_related("lines")
            .annotate(item_count=Sum("lines__quantity"))
            # Explicit: Django drops Meta.ordering from a query with an aggregate.
            .order_by("-placed_at", "-pk")
        )
        status = self.get_status()
        return orders.filter(status=status) if status else orders

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        counts = dict(
            Order.objects.order_by()
            .values_list("status")
            .annotate(n=Count("pk"))
            .values_list("status", "n")
        )
        current = self.get_status()
        base = reverse("dashboard:order_list")
        context["current_status"] = current
        context["status_filters"] = [
            {"label": "All", "count": sum(counts.values()), "url": base, "current": not current}
        ] + [
            {
                "label": status.label,
                "count": counts.get(status.value, 0),
                "url": f"{base}?status={status.value}",
                "current": status == current,
            }
            for status in OrderStatus
        ]
        return context


def override_targets(status: OrderStatus) -> list[OrderStatus]:
    """The statuses the superuser may override an order in ``status`` to (from the table)."""
    return [target for target in OrderStatus if is_allowed(status, target, Actor.OVERRIDE)]


def staff_order_context(
    order: Order,
    cancel_form: StaffCancelForm | None = None,
    override_form: OverrideForm | None = None,
    *,
    user=None,
) -> dict:
    """What the staff order page needs: the order, the actions open to staff now,
    and its full status history, newest first (who, when, old, new and reason).

    The superuser (``user``) also gets the override form, offering only the
    statuses the transition table allows an override to.
    """
    status = OrderStatus(order.status)
    can_cancel = is_allowed(status, OrderStatus.CANCELLED, Actor.STAFF)
    if cancel_form is None and can_cancel:
        cancel_form = StaffCancelForm(initial={"status": status})
    is_superuser = bool(user and user.is_active and user.is_superuser)
    targets = override_targets(status) if is_superuser else []
    if override_form is None and targets:
        override_form = OverrideForm(initial={"status": status})
    if override_form is not None:
        override_form.fields["new_status"].choices = [("", "Choose a status")] + [
            (target.value, target.label) for target in targets
        ]
    return {
        "show_override": is_superuser,
        "override_form": override_form if targets else None,
        "order": order,
        # OrderStatusChange's default ordering: newest first.
        "history": order.status_changes.select_related("changed_by"),
        "next_status": next_step(status, Actor.STAFF),
        "previous_status": previous_step(status, Actor.STAFF),
        "can_cancel": can_cancel,
        "cancel_form": cancel_form,
    }


class StaffOrderDetailView(StaffRequiredMixin, DetailView):
    """One order for staff: customer, items, total, status, advance/undo/cancel and history.

    It never shows the pickup code: staff check the code the customer brings.
    """

    template_name = "dashboard/order_detail.html"
    slug_field = "order_number"
    slug_url_kwarg = "order_number"

    def get_queryset(self):
        return Order.objects.select_related("user").prefetch_related("lines")

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.update(staff_order_context(self.object, user=self.request.user))
        return context


class OrderActionView(StaffRequiredMixin, View):
    """POST only. One staff action on an order, then back to the order page.

    The form carries the status the staff member saw. The move is worked out
    from that status and made from it only (``change_status()`` refuses it if
    the order has changed since), so a double click or two staff acting at
    once can't skip a status.
    """

    http_method_names = ["post"]
    form_class = OrderActionForm

    def target(self, seen: OrderStatus) -> OrderStatus | None:
        """Where this action moves an order that was ``seen`` in that status, if anywhere."""
        raise NotImplementedError

    def reason(self, form) -> str:
        return ""

    def success_message(self, order: Order, form) -> str:
        raise NotImplementedError

    def refusal_message(self, order: Order, seen: OrderStatus) -> str:
        if seen in (OrderStatus.PICKED_UP, OrderStatus.CANCELLED):
            return f"Order {order} is {seen.label}, so it can't be changed."
        return f"Order {order} can't do that from {seen.label}."

    def post(self, request, order_number: str):
        order = get_object_or_404(
            Order.objects.select_related("user").prefetch_related("lines"),
            order_number=order_number,
        )
        form = self.form_class(request.POST)
        if not form.is_valid():
            return self.form_invalid(order, form)
        seen = OrderStatus(form.cleaned_data["status"])
        target = self.target(seen)
        if target is None:
            if order.status != seen:
                messages.error(request, self.stale_message(order, OrderStatus(order.status)))
            else:
                messages.error(request, self.refusal_message(order, seen))
            return self.back_to(order)

        order.status = seen  # change_status() moves from the status the caller saw
        try:
            change_status(
                order, target, actor=Actor.STAFF, user=request.user, reason=self.reason(form)
            )
        except StaleStatus as stale:
            messages.error(request, self.stale_message(order, stale.current))
        except TransitionRefused:
            messages.error(request, self.refusal_message(order, seen))
        else:
            messages.success(request, self.success_message(order, form))
        return self.back_to(order)

    def form_invalid(self, order: Order, form):
        messages.error(self.request, ORDER_PAGE_OUT_OF_DATE)
        return self.back_to(order)

    def stale_message(self, order: Order, current: OrderStatus) -> str:
        return (
            f"Order {order} has changed since you opened it: it is now {current.label}. "
            "Nothing was changed, so check the order and try again."
        )

    def back_to(self, order: Order):
        return redirect("dashboard:order_detail", order_number=order.order_number)


class OrderAdvanceView(OrderActionView):
    """Move an order one step forward: Placed → Preparing → Ready for Pick Up."""

    def target(self, seen):
        return next_step(seen, Actor.STAFF)

    def refusal_message(self, order, seen):
        if seen == OrderStatus.READY:
            return (
                f"Order {order} is Ready for Pick Up. It is handed over only by checking "
                "the customer's pickup code."
            )
        return super().refusal_message(order, seen)

    def success_message(self, order, form):
        return f"Order {order} is now {order.get_status_display()}."


class OrderUndoView(OrderActionView):
    """Undo one step: Ready for Pick Up → Preparing, or Preparing → Placed."""

    def target(self, seen):
        return previous_step(seen, Actor.STAFF)

    def success_message(self, order, form):
        return f"Order {order} is back to {order.get_status_display()}."


class OrderCancelView(OrderActionView):
    """Cancel by staff, any time before pickup, with a reason the customer sees.

    The stock comes back through ``change_status()``. A missing reason shows
    the order page again with the error by the field.
    """

    form_class = StaffCancelForm

    def target(self, seen):
        allowed = is_allowed(seen, OrderStatus.CANCELLED, Actor.STAFF)
        return OrderStatus.CANCELLED if allowed else None

    def reason(self, form):
        return form.cleaned_data["reason"]

    def refusal_message(self, order, seen):
        if seen == OrderStatus.PICKED_UP:
            return f"Order {order} has been picked up, so it can't be cancelled."
        if seen == OrderStatus.CANCELLED:
            return f"Order {order} is already cancelled."
        return super().refusal_message(order, seen)

    def success_message(self, order, form):
        return (
            f"Order {order} is cancelled and its stock is back on the shelf. "
            f"The customer sees “{order.cancellation_display}”."
        )

    def form_invalid(self, order, form):
        if "status" in form.errors:
            return super().form_invalid(order, form)
        context = staff_order_context(order, cancel_form=form, user=self.request.user)
        return TemplateResponse(self.request, "dashboard/order_detail.html", context)


class OrderOverrideView(SuperuserRequiredMixin, OrderActionView):
    """POST only. The superuser override: any status the table allows an
    override to, with a required staff-only reason, logged as an override.

    Nothing leaves Cancelled, and nothing reaches Picked Up this way (only
    pickup verification does). Into Cancelled, the stock comes back and the
    customer sees "Cancelled by store", plus the optional customer message.
    """

    form_class = OverrideForm

    def post(self, request, order_number: str):
        order = get_object_or_404(
            Order.objects.select_related("user").prefetch_related("lines"),
            order_number=order_number,
        )
        form = self.form_class(request.POST)
        if not form.is_valid():
            return self.form_invalid(order, form)
        seen = OrderStatus(form.cleaned_data["status"])
        target = OrderStatus(form.cleaned_data["new_status"])
        order.status = seen  # change_status() moves from the status the caller saw
        try:
            change_status(
                order,
                target,
                actor=Actor.OVERRIDE,
                user=request.user,
                reason=form.cleaned_data["reason"],
                customer_message=form.cleaned_data["customer_message"],
            )
        except StaleStatus as stale:
            messages.error(request, self.stale_message(order, stale.current))
        except (TransitionRefused, ValueError) as refused:
            messages.error(request, f"Nothing was changed: {refused}")
        else:
            messages.success(
                request,
                f"Override saved. Order {order} is now {order.get_status_display()}, "
                "and the history records it as an override.",
            )
        return self.back_to(order)

    def form_invalid(self, order, form):
        if "status" in form.errors:
            return super().form_invalid(order, form)
        context = staff_order_context(order, override_form=form, user=self.request.user)
        return TemplateResponse(self.request, "dashboard/order_detail.html", context)


# --- Pickup verification ---------------------------------------------------------------


def is_htmx(request) -> bool:
    return request.headers.get("HX-Request") == "true"


class PickupResultMixin:
    """Renders the pickup page, or for htmx only its result region.

    htmx always gets 200, because it doesn't swap 4xx responses. Without
    JavaScript, a paused staff member gets 429 Too Many Requests.
    """

    template_name = "dashboard/pickup.html"
    partial_template_name = "dashboard/_pickup_result.html"

    def render_result(self, form, *, check=None):
        context = {"form": form, "check": check}
        if is_htmx(self.request):
            # The partial replaces only the result region, so a form error
            # (a blank code) is shown there, or htmx would swap in nothing.
            context["form_errors"] = [e for errors in form.errors.values() for e in errors]
            return TemplateResponse(self.request, self.partial_template_name, context)
        paused = check is not None and check.outcome == PickupOutcome.RATE_LIMITED
        return TemplateResponse(
            self.request, self.template_name, context, status=429 if paused else 200
        )


# never_cache: the page echoes the typed code back. sensitive_post_parameters:
# the code is masked in any exception report. The code is only ever POSTed, so
# it never appears in a URL, the server's request log or the browser history.
PICKUP_PRIVACY = [never_cache, sensitive_post_parameters("code")]


@method_decorator(PICKUP_PRIVACY, name="dispatch")
class PickupView(StaffRequiredMixin, PickupResultMixin, TemplateView):
    """Handover at the counter: staff type the customer's pickup code.

    GET shows the empty form. POST checks the code (``check_pickup_code()``,
    which changes no order) and shows the result: the customer, items, total
    and Confirm Handover for a Ready order, or why the code was refused.
    """

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.setdefault("form", PickupCodeForm())
        return context

    def post(self, request, *args, **kwargs):
        form = PickupCodeForm(request.POST)
        if not form.is_valid():
            return self.render_result(form)
        return self.render_result(
            form, check=check_pickup_code(form.cleaned_data["code"], user=request.user)
        )


@method_decorator(PICKUP_PRIVACY, name="dispatch")
class PickupConfirmView(StaffRequiredMixin, PickupResultMixin, View):
    """POST only. Confirm Handover: the code is checked again, then the order is Picked Up.

    Success: htmx gets the "Handed over" result; without JavaScript, a
    redirect back to the empty pickup page with the message (the code is
    never in the URL). A refusal (already used, no longer Ready, paused…)
    shows why, on a normal page.
    """

    http_method_names = ["post"]

    def post(self, request, *args, **kwargs):
        form = PickupCodeForm(request.POST)
        if not form.is_valid():
            return self.render_result(form)
        try:
            change = confirm_handover(form.cleaned_data["code"], user=request.user)
        except HandoverRefused as refused:
            return self.render_result(form, check=refused.check)
        order = change.order
        message = f"Handed over. Order {order} for {order.user.get_full_name()} is now Picked Up."
        if is_htmx(request):
            context = {"form": PickupCodeForm(), "handed_over": message}
            return TemplateResponse(request, self.partial_template_name, context)
        messages.success(request, message)
        return redirect("dashboard:pickup")


# --- Alert pop-up ------------------------------------------------------------------------


def alert_next(request) -> str:
    """The dashboard page the pop-up is on, for its no-JavaScript forms to return to.

    An htmx request comes from the pop-up itself, so its page is htmx's
    ``HX-Current-URL``. Only a dashboard path on this site is used.
    """
    url = request.get_full_path()
    if is_htmx(request):
        current = urlsplit(request.headers.get("HX-Current-URL", ""))
        url = current.path + (f"?{current.query}" if current.query else "")
    return safe_dashboard_url(request, url)


def safe_dashboard_url(request, url: str) -> str:
    """``url`` if it is a dashboard path on this site, else the dashboard home."""
    allowed = url_has_allowed_host_and_scheme(
        url, allowed_hosts={request.get_host()}, require_https=request.is_secure()
    )
    if allowed and url.startswith("/dashboard/"):
        return url
    return reverse("dashboard:home")


def alert_context(request, *, note: str = "", error: bool = False) -> dict:
    """What ``dashboard/_alert.html`` needs for the logged-in staff member.

    ``note`` is the result of a button press, announced by the live region
    (and shown when it is an ``error``, or when the pop-up is now hidden).
    """
    alert = alerts.alert_for(request.user)
    return {
        "alert": alert,
        "snapshot": alerts.sign_snapshot(request.user, alert),
        "alert_next": alert_next(request),
        "alert_note": note,
        "alert_error": error,
        "alert_snooze_label": snooze_label(alert.snoozed_until) if alert.snoozed_until else "",
        "alert_poll_seconds": alerts.POLL_SECONDS,
    }


@method_decorator(never_cache, name="dispatch")
class AlertPollView(StaffRequiredMixin, View):
    """GET only. The pop-up's 30-second poll (htmx).

    ``shown`` is the signed snapshot of what the page shows now. If nothing
    has changed, the answer is 204 No Content, which htmx doesn't swap, so a
    screen reader isn't told the same thing every 30 seconds.
    """

    http_method_names = ["get"]

    def get(self, request, *args, **kwargs):
        context = alert_context(request)
        shown = alerts.read_snapshot(request.user, request.GET.get("shown", ""))
        if shown is not None and shown == alerts.read_snapshot(request.user, context["snapshot"]):
            return HttpResponse(status=204)
        return TemplateResponse(request, "dashboard/_alert_update.html", context)


class AlertActionView(StaffRequiredMixin, View):
    """POST only. One choice about the pop-up (dismiss, snooze, resume).

    htmx gets the updated pop-up. Without JavaScript, a redirect back to the
    dashboard page the form was on, with a message.
    """

    http_method_names = ["post"]

    def act(self, request) -> tuple[str, bool]:
        """Make the change; return the message and whether it worked."""
        raise NotImplementedError

    def post(self, request, *args, **kwargs):
        message, ok = self.act(request)
        if is_htmx(request):
            context = alert_context(request, note=message, error=not ok)
            return TemplateResponse(request, "dashboard/_alert_update.html", context)
        (messages.success if ok else messages.error)(request, message)
        return redirect(safe_dashboard_url(request, request.POST.get("next", "")))


ALERT_CHANGED = "The alert had changed, so it wasn't dismissed. Check it and try again."


class AlertDismissView(AlertActionView):
    """Dismiss the pop-up, remembering the counts it showed (from its signed snapshot)."""

    def act(self, request):
        shown = alerts.shown_counts(request.user, request.POST.get("shown", ""))
        if shown is None:
            return ALERT_CHANGED, False
        alerts.dismiss(request.user, shown)
        return (
            "Alert dismissed. It comes back at once if there are more new orders or "
            "low-stock products, or in 15 minutes if they are still waiting.",
            True,
        )


def snooze_label(until) -> str:
    """ "midnight" or "4:15 PM", in the shop's time zone."""
    local = until.astimezone(alerts.shop_timezone())
    return "midnight" if local.time() == datetime_time.min else date_format(local, "g:i A")


class AlertSnoozeView(AlertActionView):
    """Snooze the pop-up for 1 hour or until the end of the day (``length``)."""

    def act(self, request):
        try:
            length = alerts.SnoozeLength(request.POST.get("length", ""))
        except ValueError:
            return "Choose how long to snooze the alerts for.", False
        until = alerts.snooze(request.user, length)
        return (
            f"Alerts snoozed until {snooze_label(until)}. The Orders count and "
            "Low Stock badges still show.",
            True,
        )


class AlertResumeView(AlertActionView):
    """End a snooze now."""

    def act(self, request):
        alerts.resume(request.user)
        return "Alerts are back on.", True


# --- Customer accounts -----------------------------------------------------------------


class CustomerListView(StaffRequiredMixin, ListView):
    """Every customer account (never staff or the superuser), by name, 25 per page.

    ``?q=`` narrows it to customers whose first name, last name or email
    contain every word typed.
    """

    template_name = "dashboard/customer_list.html"
    context_object_name = "customers"
    paginate_by = 25

    def get_search(self) -> str:
        return self.request.GET.get("q", "").strip()[:MAX_CUSTOMER_SEARCH_LENGTH]

    def get_queryset(self):
        customers = User.objects.customers().annotate(
            open_order_count=Count("orders", filter=Q(orders__status__in=OPEN_STATUSES))
        )
        for word in self.get_search().split():
            customers = customers.filter(
                Q(first_name__icontains=word)
                | Q(last_name__icontains=word)
                | Q(email__icontains=word)
            )
        return customers.order_by("last_name", "first_name", "email")

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["q"] = self.get_search()
        return context


MAX_CUSTOMER_SEARCH_LENGTH = 100


def customer_or_404(request, pk: int) -> User:
    """A customer account, looked up for staff. Never the staff member's own,
    another staff member's or the superuser's: those are 404 here.
    """
    return get_object_or_404(User.objects.customers().exclude(pk=request.user.pk), pk=pk)


class CustomerDetailView(StaffRequiredMixin, TemplateView):
    """One customer for staff: details, account status, open orders, recent
    orders, and the account history (every disable and enable), newest first.
    """

    template_name = "dashboard/customer_detail.html"
    recent_order_count = 10

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        customer = customer_or_404(self.request, self.kwargs["pk"])
        orders = Order.objects.filter(user=customer).prefetch_related("lines")
        context.update(
            customer=customer,
            open_orders=orders.open().order_by("placed_at", "pk"),
            recent_orders=orders.order_by("-placed_at", "-pk")[: self.recent_order_count],
            order_count=orders.count(),
            history=customer.account_status_changes.select_related("changed_by"),
        )
        return context


class CustomerStatusView(StaffRequiredMixin, TemplateView):
    """Shared by the disable and enable pages: GET shows the form, POST makes the change.

    A customer already in the state the page offers goes back to their page
    with a message, and nothing changes.
    """

    template_name = "dashboard/customer_status_form.html"
    form_class = AccountReasonForm
    disabling: bool

    def setup(self, request, *args, **kwargs):
        super().setup(request, *args, **kwargs)
        self.customer = None

    def get_customer(self) -> User:
        if self.customer is None:
            self.customer = customer_or_404(self.request, self.kwargs["pk"])
        return self.customer

    def already_message(self, customer: User) -> str:
        state = "disabled" if self.disabling else "enabled"
        return f"{customer.get_full_name()}'s account is already {state}. Nothing was changed."

    def back_to(self, customer: User):
        return redirect("dashboard:customer_detail", pk=customer.pk)

    def get(self, request, *args, **kwargs):
        customer = self.get_customer()
        if customer.is_active != self.disabling:
            messages.info(request, self.already_message(customer))
            return self.back_to(customer)
        return self.render_to_response(self.get_context_data(form=self.form_class()))

    def post(self, request, *args, **kwargs):
        customer = self.get_customer()
        form = self.form_class(request.POST)
        if not form.is_valid():
            return self.render_to_response(self.get_context_data(form=form))
        try:
            message = self.change(customer, form)
        except AccountUnchanged:
            messages.info(request, self.already_message(customer))
        except (TransitionRefused, ValueError) as refused:
            messages.error(request, f"Nothing was changed: {refused}")
        else:
            messages.success(request, message)
        return self.back_to(customer)

    def change(self, customer: User, form) -> str:
        """Make the change; return the success message."""
        raise NotImplementedError

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        customer = self.get_customer()
        context.update(customer=customer, disabling=self.disabling)
        if self.disabling:
            context["open_orders"] = (
                Order.objects.open()
                .filter(user=customer)
                .prefetch_related("lines")
                .order_by("placed_at", "pk")
            )
        return context


class CustomerDisableView(CustomerStatusView):
    """Disable a customer: required reason, and an unticked "cancel open orders too" box."""

    form_class = DisableCustomerForm
    disabling = True

    def change(self, customer, form):
        result = disable_customer(
            customer,
            by=self.request.user,
            reason=form.cleaned_data["reason"],
            cancel_open_orders=form.cleaned_data["cancel_open_orders"],
        )
        message = f"{customer.get_full_name()}'s account is disabled and they are logged out."
        if result.cancelled_orders:
            numbers = ", ".join(str(order) for order in result.cancelled_orders)
            count = len(result.cancelled_orders)
            message += (
                f" {count} open order{pluralize(count)} cancelled, stock put back: {numbers}."
            )
        else:
            open_count = Order.objects.open().filter(user=customer).count()
            if open_count:
                message += (
                    f" {open_count} open order{pluralize(open_count)} "
                    f"left as {pluralize(open_count, 'it is,they are')}."
                )
        return message


class CustomerEnableView(CustomerStatusView):
    """Enable a disabled customer again, with a required reason."""

    disabling = False

    def change(self, customer, form):
        enable_customer(customer, by=self.request.user, reason=form.cleaned_data["reason"])
        return f"{customer.get_full_name()}'s account is enabled. They can log in again."


# --- Analytics ---------------------------------------------------------------------


class AnalyticsView(StaffRequiredMixin, TemplateView):
    """Revenue, order counts, best-sellers and low stock, for ``?period=week|month|all``.

    The figures come from ``dashboard.analytics``. An unknown period shows All
    time. The low-stock list is always what is low right now.
    """

    template_name = "dashboard/analytics.html"
    http_method_names = ["get", "head", "options"]

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        period = analytics.parse_period(self.request.GET.get("period"))
        report = analytics.analytics_for(period)
        base = reverse("dashboard:analytics")
        context["report"] = report
        context["period_filters"] = [
            {
                "label": choice.label,
                "url": base if choice == analytics.DEFAULT_PERIOD else f"{base}?period={choice}",
                "current": choice == period,
            }
            for choice in analytics.Period
        ]
        return context


# --- Staff accounts (the superuser only) -------------------------------------------


class StaffListView(SuperuserRequiredMixin, ListView):
    """Every staff account, the superuser included, by name.

    Each plain staff account has a "Remove staff rights" link. The superuser
    has none: its rights can't be removed here.
    """

    template_name = "dashboard/staff_list.html"
    context_object_name = "staff_members"
    paginate_by = 25

    def get_queryset(self):
        return User.objects.filter(is_staff=True).order_by(
            "-is_superuser", "last_name", "first_name", "email"
        )


class StaffCreateView(SuperuserRequiredMixin, FormView):
    """Add a new staff account (``create_staff()``): never a superuser, never an
    existing account.
    """

    form_class = StaffCreateForm
    template_name = "dashboard/staff_form.html"
    # FormView also accepts PUT; this page is a plain HTML form.
    http_method_names = ["get", "post", "head", "options"]

    def form_valid(self, form):
        data = form.cleaned_data
        try:
            account = create_staff(
                email=data["email"],
                first_name=data["first_name"],
                last_name=data["last_name"],
                password=data["password1"],
                by=self.request.user,
            )
        except EmailInUse:
            # Taken by another request since the form was checked.
            form.add_error("email", EMAIL_IN_USE)
            return self.form_invalid(form)
        except ValidationError as invalid:
            form.add_error("password2", invalid)
            return self.form_invalid(form)
        messages.success(
            self.request,
            f"Added {account.get_full_name()} as staff. They can log in with "
            f"{account.email} and the password you chose.",
        )
        return redirect("dashboard:staff_list")


class StaffRemoveView(SuperuserRequiredMixin, TemplateView):
    """GET: "Remove staff rights?" POST: ``remove_staff()``, then back to the list.

    Never the superuser's own account or another superuser's (404). An account
    with no staff rights left goes back to the list with a message.
    """

    template_name = "dashboard/staff_remove.html"

    def get_member(self) -> User:
        return get_object_or_404(
            User.objects.filter(is_superuser=False).exclude(pk=self.request.user.pk),
            pk=self.kwargs["pk"],
        )

    def not_staff(self, member: User):
        messages.info(
            self.request, f"{member.get_full_name()} has no staff rights. Nothing was changed."
        )
        return redirect("dashboard:staff_list")

    def get(self, request, *args, **kwargs):
        member = self.get_member()
        if not member.is_staff:
            return self.not_staff(member)
        return self.render_to_response(self.get_context_data(member=member))

    def post(self, request, *args, **kwargs):
        member = self.get_member()
        try:
            remove_staff(member, by=request.user)
        except NotStaff:
            return self.not_staff(member)
        except AccountChangeRefused as refused:
            messages.error(request, f"Nothing was changed: {refused}")
            return redirect("dashboard:staff_list")
        messages.success(
            request,
            f"{member.get_full_name()} is no longer staff. Their account, orders and "
            "history are kept, and the dashboard now refuses them.",
        )
        return redirect("dashboard:staff_list")
