"""Every staff page lives here, under ``/dashboard/``.

Each new route must also be registered in ``dashboard/tests/routes.py``, or the
access test fails.
"""

from django.urls import path

from orders import converters  # noqa: F401  (registers <order_number:…>)

from . import views

app_name = "dashboard"

urlpatterns = [
    path("", views.DashboardHomeView.as_view(), name="home"),
    path("products/", views.ProductListView.as_view(), name="product_list"),
    path("products/new/", views.ProductCreateView.as_view(), name="product_create"),
    path("products/<int:pk>/edit/", views.ProductUpdateView.as_view(), name="product_edit"),
    path("products/<int:pk>/stock/", views.ProductStockView.as_view(), name="product_stock"),
    path("orders/", views.OrderListView.as_view(), name="order_list"),
    path(
        "orders/<order_number:order_number>/",
        views.StaffOrderDetailView.as_view(),
        name="order_detail",
    ),
    path(
        "orders/<order_number:order_number>/advance/",
        views.OrderAdvanceView.as_view(),
        name="order_advance",
    ),
    path(
        "orders/<order_number:order_number>/undo/",
        views.OrderUndoView.as_view(),
        name="order_undo",
    ),
    path(
        "orders/<order_number:order_number>/cancel/",
        views.OrderCancelView.as_view(),
        name="order_cancel",
    ),
    path(
        "orders/<order_number:order_number>/override/",
        views.OrderOverrideView.as_view(),
        name="order_override",
    ),
    path("pickup/", views.PickupView.as_view(), name="pickup"),
    path("pickup/confirm/", views.PickupConfirmView.as_view(), name="pickup_confirm"),
    path("customers/", views.CustomerListView.as_view(), name="customer_list"),
    path("customers/<int:pk>/", views.CustomerDetailView.as_view(), name="customer_detail"),
    path(
        "customers/<int:pk>/disable/",
        views.CustomerDisableView.as_view(),
        name="customer_disable",
    ),
    path(
        "customers/<int:pk>/enable/",
        views.CustomerEnableView.as_view(),
        name="customer_enable",
    ),
    path("alerts/", views.AlertPollView.as_view(), name="alerts"),
    path("alerts/dismiss/", views.AlertDismissView.as_view(), name="alerts_dismiss"),
    path("alerts/snooze/", views.AlertSnoozeView.as_view(), name="alerts_snooze"),
    path("alerts/resume/", views.AlertResumeView.as_view(), name="alerts_resume"),
    path("analytics/", views.AnalyticsView.as_view(), name="analytics"),
    path("staff/", views.StaffListView.as_view(), name="staff_list"),
    path("staff/new/", views.StaffCreateView.as_view(), name="staff_create"),
    path("staff/<int:pk>/remove/", views.StaffRemoveView.as_view(), name="staff_remove"),
]
