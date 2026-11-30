from django.urls import path

from . import (
    converters,  # noqa: F401  (registers <order_number:…>)
    views,
)

app_name = "orders"

urlpatterns = [
    path("", views.OrderListView.as_view(), name="list"),
    path("place/", views.PlaceOrderView.as_view(), name="place"),
    path("<order_number:order_number>/", views.OrderDetailView.as_view(), name="detail"),
    path("<order_number:order_number>/qr/", views.OrderQRView.as_view(), name="qr"),
    path("<order_number:order_number>/cancel/", views.OrderCancelView.as_view(), name="cancel"),
]
