"""Customer order pages. Logged-in users only, and only their own orders.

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
from django.views.generic import DetailView

from cart.views import cart_context

from .forms import OUT_OF_DATE, CheckoutForm
from .models import Order
from .qr import qr_png
from .services import CheckoutRefused, EmptyCart, StaleSubmission, place_order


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


@method_decorator(never_cache, name="dispatch")
class OrderQRView(LoginRequiredMixin, View):
    """The order's pickup code as a PNG QR code. It encodes the code as shown: ``K7F-29Q``."""

    http_method_names = ["get"]

    def get(self, request, order_number: str):
        order = get_object_or_404(Order.objects.for_user(request.user), order_number=order_number)
        return HttpResponse(qr_png(order.pickup_code_display), content_type="image/png")
