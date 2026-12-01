from django.conf import settings
from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth import views as auth_views
from django.contrib.auth.mixins import LoginRequiredMixin
from django.contrib.messages.views import SuccessMessageMixin
from django.shortcuts import redirect
from django.urls import reverse_lazy
from django.views.generic import CreateView, UpdateView

from .emails import ResetPasswordForm
from .forms import EmailAuthenticationForm, ProfileForm, SignUpForm
from .lockout import clear_lockout
from .models import User


class SignUpView(CreateView):
    """Create a customer account, then log the new customer straight in."""

    form_class = SignUpForm
    template_name = "accounts/signup.html"
    success_url = reverse_lazy("catalog:index")

    def dispatch(self, request, *args, **kwargs):
        if request.user.is_authenticated:
            return redirect(settings.LOGIN_REDIRECT_URL)
        return super().dispatch(request, *args, **kwargs)

    def form_valid(self, form):
        response = super().form_valid(form)
        login(self.request, self.object, backend="django.contrib.auth.backends.ModelBackend")
        # Same safe default as login without "Remember me": end at browser close.
        self.request.session.set_expiry(0)
        messages.success(
            self.request, f"Welcome to the Buff Shop, {self.object.first_name}! You're signed up."
        )
        return response


class LoginView(auth_views.LoginView):
    """Email login. "Remember me" keeps the session for two weeks."""

    form_class = EmailAuthenticationForm
    template_name = "accounts/login.html"
    redirect_authenticated_user = True

    def form_valid(self, form):
        response = super().form_valid(form)
        if form.cleaned_data.get("remember_me"):
            self.request.session.set_expiry(settings.SESSION_COOKIE_AGE)
        else:
            self.request.session.set_expiry(0)
        return response


class LogoutView(auth_views.LogoutView):
    """Log out (POST only) and say so."""

    def post(self, request, *args, **kwargs):
        response = super().post(request, *args, **kwargs)
        messages.info(request, "You have been logged out.")
        return response


class ProfileView(LoginRequiredMixin, SuccessMessageMixin, UpdateView):
    """The logged-in user's own name. Email is shown but can't be changed here."""

    form_class = ProfileForm
    template_name = "accounts/profile.html"
    success_url = reverse_lazy("accounts:profile")
    success_message = "Your name has been saved."
    # Not "user" (UpdateView's default for this model), which would replace the
    # logged-in user the header greets.
    context_object_name = "account"

    def get_object(self, queryset=None):
        # A fresh copy, not request.user: a refused form changes the copy it
        # checks, and the header must keep showing the saved name.
        return User.objects.get(pk=self.request.user.pk)


class PasswordChangeView(auth_views.PasswordChangeView):
    """Change password (current one, then the new one twice, with the four rules).

    Django keeps this browser logged in (``update_session_auth_hash``). Every
    other session for the user ends on its next request, because its stored
    password hash no longer matches.
    """

    template_name = "accounts/password_change.html"
    success_url = reverse_lazy("accounts:profile")

    def form_valid(self, form):
        response = super().form_valid(form)
        messages.success(
            self.request,
            "Your password has been changed. Any other devices using your account "
            "have been logged out.",
        )
        return response


class PasswordResetView(auth_views.PasswordResetView):
    """Ask for an email and send a one-time reset link (printed to the console in dev).

    The next page says the same thing whether or not the email has an account.
    """

    form_class = ResetPasswordForm
    template_name = "accounts/password_reset_form.html"
    subject_template_name = "accounts/emails/password_reset_subject.txt"
    email_template_name = "accounts/emails/password_reset_body.txt"
    success_url = reverse_lazy("accounts:password_reset_done")

    def form_valid(self, form):
        # Links start with SITE_URL, like the Ready email, not with whatever
        # host the request claimed.
        self.extra_email_context = {"site_url": settings.SITE_URL}
        return super().form_valid(form)


class PasswordResetDoneView(auth_views.PasswordResetDoneView):
    template_name = "accounts/password_reset_done.html"


class PasswordResetConfirmView(auth_views.PasswordResetConfirmView):
    """Set a new password from the emailed link.

    The link works once: setting the password changes the hash its token is
    built from. The new password ends every existing session (Django's
    session-hash check), and the email's login lockout is cleared.
    """

    template_name = "accounts/password_reset_confirm.html"
    success_url = reverse_lazy("accounts:password_reset_complete")

    def form_valid(self, form):
        response = super().form_valid(form)
        clear_lockout(form.user.email)
        return response


class PasswordResetCompleteView(auth_views.PasswordResetCompleteView):
    template_name = "accounts/password_reset_complete.html"
