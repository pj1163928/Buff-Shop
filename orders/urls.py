from django.urls import path, register_converter

from . import views


class OrderNumberConverter:
    """Matches an order number such as ``BUF-2026-01042`` in a URL."""

    regex = r"BUF-[0-9]{4}-[0-9]{5,}"

    def to_python(self, value: str) -> str:
        return value

    def to_url(self, value: str) -> str:
        return value


register_converter(OrderNumberConverter, "order_number")

app_name = "orders"

urlpatterns = [
    path("", views.OrderListView.as_view(), name="list"),
    path("place/", views.PlaceOrderView.as_view(), name="place"),
    path("<order_number:order_number>/", views.OrderDetailView.as_view(), name="detail"),
    path("<order_number:order_number>/qr/", views.OrderQRView.as_view(), name="qr"),
    path("<order_number:order_number>/cancel/", views.OrderCancelView.as_view(), name="cancel"),
]
