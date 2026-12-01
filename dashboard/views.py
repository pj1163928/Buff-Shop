from django.contrib import messages
from django.core.paginator import Paginator
from django.db.models import Count, Sum
from django.http import HttpResponseBadRequest
from django.shortcuts import get_object_or_404, redirect
from django.template.response import TemplateResponse
from django.urls import reverse
from django.utils.decorators import method_decorator
from django.views import View
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters
from django.views.generic import CreateView, DetailView, ListView, TemplateView, UpdateView

from catalog.models import Product
from catalog.services import create_product, update_product
from orders.models import Order, OrderStatus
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

from .access import StaffRequiredMixin
from .forms import (
    STOCK_FORMS,
    OrderActionForm,
    PickupCodeForm,
    ProductCreateForm,
    ProductForm,
    ReceiveStockForm,
    StaffCancelForm,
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


def staff_order_context(order: Order, cancel_form: StaffCancelForm | None = None) -> dict:
    """What the staff order page needs: the order, the actions open to staff now,
    and its full status history, newest first (who, when, old, new and reason).
    """
    status = OrderStatus(order.status)
    can_cancel = is_allowed(status, OrderStatus.CANCELLED, Actor.STAFF)
    if cancel_form is None and can_cancel:
        cancel_form = StaffCancelForm(initial={"status": status})
    return {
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
        context.update(staff_order_context(self.object))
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
        context = staff_order_context(order, cancel_form=form)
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
