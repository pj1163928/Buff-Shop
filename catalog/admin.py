from django.contrib import admin
from django.db import models

from .forms import ProductImageField
from .models import Category, Product
from .services import create_product, update_product


@admin.register(Category)
class CategoryAdmin(admin.ModelAdmin):
    """Categories are edited only here (no dashboard pages)."""

    list_display = ("name",)
    search_fields = ("name",)


@admin.register(Product)
class ProductAdmin(admin.ModelAdmin):
    """Emergency data tool. Stock is read-only: it changes only through recorded actions."""

    list_display = ("title", "category", "price", "stock", "low_stock_threshold", "is_active")
    list_filter = ("category", "is_active")
    search_fields = ("title", "description")
    readonly_fields = ("stock",)
    # The same checks and resizing as the dashboard. Admin keeps its own
    # "Clear" checkbox widget.
    formfield_overrides = {
        models.ImageField: {
            "form_class": ProductImageField,
            "widget": admin.widgets.AdminFileWidget,
        }
    }

    def save_model(self, request, obj, form, change):
        # The same paths as the dashboard: an edit never writes stock (which
        # would undo any stock change since the page loaded), and a replaced
        # photo's old file is deleted after the save commits.
        if change:
            update_product(obj)
        else:
            create_product(obj, opening_stock=0, user=request.user)
