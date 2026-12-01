"""Settings shared by every environment.

Environment-specific values live in ``dev.py`` and ``prod.py``, which import
everything from here.
"""

from datetime import timedelta
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent.parent

INSTALLED_APPS = [
    # Django admin, superuser only (config/admin.py).
    "config.apps.SuperuserAdminConfig",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    # Login lockout (5 failures lock that email for 15 minutes).
    "axes",
    # Project apps
    "accounts",
    "catalog",
    "stock",
    "cart",
    "orders",
    "dashboard",
    "demo",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    # Last, as django-axes requires: turns a locked-out login into the lockout page.
    "axes.middleware.AxesMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                # "Cart (N)" in the header: lazy, one query, logged-in users only.
                "cart.context_processors.cart_item_count",
                # "Orders (N)" in the dashboard menu: lazy, one query, staff only.
                "dashboard.context_processors.placed_order_count",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"

# --- Database -----------------------------------------------------------------
# SQLite is the target database everywhere (dev, demo and production settings).
#
# transaction_mode="IMMEDIATE" (Django 5.1+) makes every transaction take
# SQLite's write lock as soon as it starts, so concurrent writers queue up
# instead of failing part-way through with "database is locked".
# timeout=20 is the busy timeout: a writer waits up to 20 seconds for the lock.
#
# Because every transaction holds the write lock for its whole length:
#   * keep transaction.atomic() blocks short;
#   * never make network calls or send email inside one (use
#     transaction.on_commit() to send after the commit);
#   * ATOMIC_REQUESTS stays False, so a whole request is never one transaction.
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": BASE_DIR / "db.sqlite3",
        "ATOMIC_REQUESTS": False,
        "OPTIONS": {
            "transaction_mode": "IMMEDIATE",
            "timeout": 20,
        },
    }
}

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# --- Accounts -----------------------------------------------------------------
AUTH_USER_MODEL = "accounts.User"

# AxesStandaloneBackend comes first: it refuses a locked-out email before the
# password is even checked. It never logs anyone in itself.
AUTHENTICATION_BACKENDS = [
    "axes.backends.AxesStandaloneBackend",
    "django.contrib.auth.backends.ModelBackend",
]

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

# --- Login lockout (django-axes) ----------------------------------------------
# 5 failed logins lock that EMAIL for 15 minutes. The lock follows the email,
# never the IP address, so one student can't lock out a whole campus network.
# Unknown emails are counted and locked exactly like real ones, so the lockout
# never reveals whether an account exists. Rules: docs/business-rules.md.
AXES_FAILURE_LIMIT = 5
AXES_COOLOFF_TIME = timedelta(minutes=15)
AXES_LOCKOUT_PARAMETERS = ["username"]
# Axes's database handler, with the lock ending at exactly 15 minutes.
AXES_HANDLER = "accounts.lockout.LockoutHandler"
# The login form posts the email as "username" (Django's AuthenticationForm).
AXES_USERNAME_FORM_FIELD = "username"
# Lowercased and trimmed like every stored email, so "PAT@x.edu" and
# "pat@x.edu" share one count.
AXES_USERNAME_CALLABLE = "accounts.lockout.lockout_username"
# The login page with "Try again in N minutes." (HTTP 429).
AXES_LOCKOUT_CALLABLE = "accounts.lockout.lockout_response"
# The lock is a fixed 15 minutes from the 5th failure: attempts while locked
# don't restart it (like the pickup-code pause), so the time shown is true.
AXES_RESET_COOL_OFF_ON_FAILURE_DURING_LOCKOUT = False
# A successful login clears the count.
AXES_RESET_ON_SUCCESS = True
# Don't keep a record of every successful login: the app doesn't need it.
AXES_DISABLE_ACCESS_LOG = True

SILENCED_SYSTEM_CHECKS = [
    # axes.W006 warns that the lockout isn't keyed on the IP address. That is
    # deliberate (PRD user story 8): students share campus IP addresses.
    "axes.W006",
]

LOGIN_URL = "accounts:login"
LOGIN_REDIRECT_URL = "catalog:index"
LOGOUT_REDIRECT_URL = "catalog:index"

# "Remember me" keeps the session for SESSION_COOKIE_AGE (two weeks). Without it,
# the login view makes the session end when the browser closes.
SESSION_COOKIE_AGE = 60 * 60 * 24 * 14
SESSION_EXPIRE_AT_BROWSER_CLOSE = False

# --- Internationalisation -----------------------------------------------------
LANGUAGE_CODE = "en-us"
TIME_ZONE = "America/Chicago"
USE_I18N = True
USE_TZ = True

# --- Static files -------------------------------------------------------------
STATIC_URL = "static/"
STATICFILES_DIRS = [BASE_DIR / "static"]
STATIC_ROOT = BASE_DIR / "staticfiles"

# --- Uploaded files (product images) ------------------------------------------
# Kept apart from the committed static assets: media/ is gitignored and holds
# only files uploaded through the app. Dev serves it from config/urls.py.
MEDIA_URL = "media/"
MEDIA_ROOT = BASE_DIR / "media"

# --- Demo data ----------------------------------------------------------------
# seed_demo refuses to run unless this is True. Only dev.py turns it on, so the
# command can never touch a production database (independent of DEBUG).
ALLOW_DEMO_SEED = False

# --- Email links --------------------------------------------------------------
# Emails are sent outside any request, so links in them are built from this.
# prod.py reads it from DJANGO_SITE_URL.
SITE_URL = "http://localhost:8000"

# --- Logging ------------------------------------------------------------------
# The project's own loggers (e.g. "orders.emails" when a Ready email can't be
# sent) print to the console with a timestamp. Never log a pickup code.
# Exception reports (debug pages, error emails) mask pickup codes everywhere,
# not just in the decorated views and functions (config/error_reports.py).
DEFAULT_EXCEPTION_REPORTER_FILTER = "config.error_reports.PickupCodeSafeExceptionReporterFilter"

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "timestamped": {"format": "{asctime} {levelname} {name}: {message}", "style": "{"},
    },
    "handlers": {
        "console": {"class": "logging.StreamHandler", "formatter": "timestamped"},
    },
    "loggers": {
        app: {"handlers": ["console"], "level": "INFO"}
        for app in ("accounts", "catalog", "stock", "cart", "orders", "dashboard", "demo")
    },
}
