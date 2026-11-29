"""Customer order pages: history, one order, its QR code, placing and cancelling.

Logged-in users only, and only their own orders.

Every order lookup goes through ``Order.objects.for_user()``, so another
user's order (or its QR code) is "not found", never "access denied".
Pages that show the pickup code are sent with ``never_cache``, so the code
isn't kept by the browser cache or anything in between.
"""

from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect
from django.template.response import TemplateResponse
from django.utils.decorators import method_decorator
from django.views import View
from django.views.decorators.cache import never_cache
from django.views.generic import DetailView, ListView

from cart.views import cart_context

from .forms import OUT_OF_DATE, CheckoutForm
from .models import Order, OrderStatus
from .qr import qr_png
from .services import (
    CheckoutRefused,
    EmptyCart,
    StaleStatus,
    StaleSubmission,
    TransitionRefused,
    change_status,
    place_order,
)
from .transitions import Actor, is_allowed


def customer_can_cancel(order: Order) -> bool:
    """Whether the transition table lets the customer cancel ``order`` now."""
    return is_allowed(order.status, OrderStatus.CANCELLED, Actor.CUSTOMER)


class OrderListView(LoginRequiredMixin, ListView):
    """The customer's order history, newest first: date, items, total and status."""

    template_name = "orders/list.html"
    context_object_name = "orders"
    paginate_by = 10

    def get_queryset(self):
        return Order.objects.for_user(self.request.user).prefetch_related("lines")


class PlaceOrderView(LoginRequiredMixin, View):
    """POST only. "Place Order (Pay at Pickup)" on the cart page.

    On success it redirects to the order's confirmation page. If any item is
    short it shows the cart again, naming every short item; nothing changed.
    """

    http_method_names = ["post"]

    def post(self, request):
        form = CheckoutForm(request.POST)
        if not form.is_valid():
            messages.error(request, OUT_OF_DATE)
            return redirect("cart:detail")
        try:
            placed = place_order(request.user, submission_token=form.cleaned_data["token"])
        except StaleSubmission:
            messages.error(request, OUT_OF_DATE)
            return redirect("cart:detail")
        except EmptyCart:
            messages.error(request, "Your cart is empty, so there was nothing to order.")
            return redirect("cart:detail")
        except CheckoutRefused as refused:
            context = {**cart_context(request.user), "short_items": refused.short_items}
            return TemplateResponse(request, "cart/detail.html", context)

        order = placed.order
        if placed.created:
            messages.success(
                request,
                f"Order {order.order_number} is placed. "
                f"Pay ${order.total} in person when you pick it up.",
            )
        else:
            messages.info(
                request,
                f"You already placed order {order.order_number}, so it wasn't placed again.",
            )
        return redirect("orders:detail", order_number=order.order_number)


@method_decorator(never_cache, name="dispatch")
class OrderDetailView(LoginRequiredMixin, DetailView):
    """One of the customer's orders: number, status, items, total, pickup code and QR code.

    It is also the confirmation page that checkout lands on.
    """

    template_name = "orders/detail.html"
    context_object_name = "order"
    slug_field = "order_number"
    slug_url_kwarg = "order_number"

    def get_queryset(self):
        return Order.objects.for_user(self.request.user).prefetch_related("lines")

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        order = self.object
        context["can_cancel"] = customer_can_cancel(order)
        # Oldest first, so it reads as a timeline after "Placed".
        context["history"] = order.status_changes.select_related("changed_by").order_by(
            "changed_at", "pk"
        )
        return context


@method_decorator(never_cache, name="dispatch")
class OrderQRView(LoginRequiredMixin, View):
    """The order's pickup code as a PNG QR code. It encodes the code as shown: ``K7F-29Q``."""

    http_method_names = ["get"]

    def get(self, request, order_number: str):
        order = get_object_or_404(Order.objects.for_user(request.user), order_number=order_number)
        return HttpResponse(qr_png(order.pickup_code_display), content_type="image/png")


class OrderCancelView(LoginRequiredMixin, View):
    """Cancel one of the customer's own orders, while it is still Placed.

    GET asks "are you sure?" (cancelling can't be undone); POST cancels through
    ``change_status()``, which restores the stock. Either way, an order that
    can't be cancelled any more goes back to its page with a message saying why.
    """

    http_method_names = ["get", "post"]

    def get_order(self, order_number: str) -> Order:
        queryset = Order.objects.for_user(self.request.user).prefetch_related("lines")
        return get_object_or_404(queryset, order_number=order_number)

    def get(self, request, order_number: str):
        order = self.get_order(order_number)
        if not customer_can_cancel(order):
            self.explain_refusal(order, OrderStatus(order.status))
            return redirect("orders:detail", order_number=order.order_number)
        return TemplateResponse(request, "orders/cancel.html", {"order": order})

    def post(self, request, order_number: str):
        order = self.get_order(order_number)
        try:
            change_status(order, OrderStatus.CANCELLED, actor=Actor.CUSTOMER, user=request.user)
        except StaleStatus as stale:
            self.explain_refusal(order, stale.current)
        except TransitionRefused:
            self.explain_refusal(order, OrderStatus(order.status))
        else:
            messages.success(
                request,
                f"Order {order.order_number} is cancelled. You don't owe anything for it.",
            )
        return redirect("orders:detail", order_number=order.order_number)

    def explain_refusal(self, order: Order, status: OrderStatus) -> None:
        if status == OrderStatus.CANCELLED:
            messages.info(self.request, f"Order {order.order_number} is already cancelled.")
        else:
            messages.error(
                self.request,
                f"Order {order.order_number} can't be cancelled now: it is {status.label}. "
                "Orders can be cancelled only until we start preparing them. "
                "Please ask at the shop if you need to change it.",
            )
