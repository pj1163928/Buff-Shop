from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as DjangoUserAdmin

from .forms import AdminSignUpForm, AdminUserChangeForm
from .models import AccountStatusChange, User


@admin.register(User)
class UserAdmin(DjangoUserAdmin):
    """Django's user admin, adapted for email login with no username."""

    form = AdminUserChangeForm
    add_form = AdminSignUpForm
    ordering = ("email",)
    list_display = ("email", "first_name", "last_name", "is_staff", "is_active")
    search_fields = ("email", "first_name", "last_name")
    fieldsets = (
        (None, {"fields": ("email", "password")}),
        ("Personal info", {"fields": ("first_name", "last_name")}),
        (
            "Permissions",
            {"fields": ("is_active", "is_staff", "is_superuser", "groups", "user_permissions")},
        ),
        ("Important dates", {"fields": ("last_login", "date_joined")}),
    )
    add_fieldsets = (
        (
            None,
            {
                "classes": ("wide",),
                "fields": (
                    "email",
                    "first_name",
                    "last_name",
                    "usable_password",
                    "password1",
                    "password2",
                ),
            },
        ),
    )


@admin.register(AccountStatusChange)
class AccountStatusChangeAdmin(admin.ModelAdmin):
    """View-only. Account history is append-only, written by ``accounts.services`` alone."""

    list_display = ("changed_at", "user", "action", "changed_by", "reason")
    list_filter = ("action",)
    search_fields = ("user__email", "changed_by__email", "reason")
    list_select_related = ("user", "changed_by")

    def has_add_permission(self, request) -> bool:
        return False

    def has_change_permission(self, request, obj=None) -> bool:
        return False

    def has_delete_permission(self, request, obj=None) -> bool:
        return False
