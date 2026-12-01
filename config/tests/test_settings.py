import os
import subprocess
import sys
from pathlib import Path

from django.conf import settings

BASE_DIR = Path(settings.BASE_DIR)


def test_sqlite_uses_immediate_transactions_with_busy_timeout():
    db = settings.DATABASES["default"]
    assert db["ENGINE"] == "django.db.backends.sqlite3"
    assert db["OPTIONS"]["transaction_mode"] == "IMMEDIATE"
    assert db["OPTIONS"]["timeout"] == 20
    assert db["ATOMIC_REQUESTS"] is False


def test_dev_uses_console_email_backend():
    # Read the dev module itself: the test runner swaps in an in-memory mailer.
    from config.settings import dev

    assert dev.MAILERS["default"]["BACKEND"] == "django.core.mail.backends.console.EmailBackend"


def test_custom_user_model_is_configured():
    assert settings.AUTH_USER_MODEL == "accounts.User"


def test_four_default_password_validators():
    names = [v["NAME"].rsplit(".", 1)[1] for v in settings.AUTH_PASSWORD_VALIDATORS]
    assert names == [
        "UserAttributeSimilarityValidator",
        "MinimumLengthValidator",
        "CommonPasswordValidator",
        "NumericPasswordValidator",
    ]


def _run_manage(*args, env_overrides):
    env = {k: v for k, v in os.environ.items() if not k.startswith("DJANGO_")}
    env.update(env_overrides)
    return subprocess.run(
        [sys.executable, "manage.py", *args],
        cwd=BASE_DIR,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )


def test_production_settings_pass_check_deploy():
    result = _run_manage(
        "check",
        "--deploy",
        "--fail-level",
        "WARNING",
        env_overrides={
            "DJANGO_SETTINGS_MODULE": "config.settings.prod",
            "DJANGO_SECRET_KEY": "test-only-" + "k8Qz2xWv9Lm4Rt7Yp3Nc6Bh1Jd5Gf0Sa" * 2,
            "DJANGO_ALLOWED_HOSTS": "shop.example.edu",
        },
    )
    assert result.returncode == 0, result.stdout + result.stderr


def test_production_settings_refuse_to_start_without_secret_key():
    result = _run_manage(
        "check",
        env_overrides={
            "DJANGO_SETTINGS_MODULE": "config.settings.prod",
            "DJANGO_ALLOWED_HOSTS": "shop.example.edu",
        },
    )
    assert result.returncode != 0
    assert "DJANGO_SECRET_KEY" in result.stderr


def _prod_site_url(**env) -> str:
    result = _run_manage(
        "shell",
        "-c",
        "from django.conf import settings; print(settings.SITE_URL)",
        env_overrides={
            "DJANGO_SETTINGS_MODULE": "config.settings.prod",
            "DJANGO_SECRET_KEY": "test-only-" + "k8Qz2xWv9Lm4Rt7Yp3Nc6Bh1Jd5Gf0Sa" * 2,
            "DJANGO_ALLOWED_HOSTS": "shop.example.edu,.example.edu",
            **env,
        },
    )
    assert result.returncode == 0, result.stderr
    return result.stdout.strip().splitlines()[-1]  # after the shell's own notices


def test_email_links_use_localhost_in_development():
    from config.settings import dev

    assert dev.SITE_URL == "http://localhost:8000"


def test_production_email_links_default_to_https_on_the_first_allowed_host():
    assert _prod_site_url() == "https://shop.example.edu"


def test_production_email_links_can_be_set_explicitly():
    assert _prod_site_url(DJANGO_SITE_URL="https://buffshop.example.edu") == (
        "https://buffshop.example.edu"
    )


def test_production_settings_can_never_enable_the_demo_pickup_code():
    """The fixed demo code needs ALLOW_DEMO_SEED, DEBUG and DEMO_PICKUP_CODE; prod has none."""
    result = _run_manage(
        "shell",
        "-c",
        "from django.conf import settings; from demo.seed import demo_pickup_code; "
        "print(settings.ALLOW_DEMO_SEED, settings.DEBUG, "
        "hasattr(settings, 'DEMO_PICKUP_CODE'), demo_pickup_code())",
        env_overrides={
            "DJANGO_SETTINGS_MODULE": "config.settings.prod",
            "DJANGO_SECRET_KEY": "test-only-" + "k8Qz2xWv9Lm4Rt7Yp3Nc6Bh1Jd5Gf0Sa" * 2,
            "DJANGO_ALLOWED_HOSTS": "shop.example.edu",
        },
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip().splitlines()[-1] == "False False False None"


def test_only_dev_settings_define_the_demo_pickup_code():
    from config.settings import base, dev

    assert not hasattr(base, "DEMO_PICKUP_CODE")
    assert dev.DEMO_PICKUP_CODE == "K7F29Q"
    assert "DEMO_PICKUP_CODE" not in (BASE_DIR / "config/settings/prod.py").read_text()
