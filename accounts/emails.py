"""The password reset email, sent so its link stays on one line."""

import email.policy
import logging

from django.contrib.auth.forms import PasswordResetForm
from django.core.mail import EmailMultiAlternatives
from django.template import loader

logger = logging.getLogger(__name__)

# RFC 5322's hard limit for a line in an email (2.1.1), not counting CRLF.
MAX_EMAIL_LINE_LENGTH = 998


class LongLinkEmail(EmailMultiAlternatives):
    """A plain-text email that may hold one long link and still go as readable text.

    Python's email package switches a body to quoted-printable when any line is
    longer than 78 characters (the "should" limit), which breaks the link with
    "=" signs in the development console. A reset link is about 95 characters,
    and Django's token alone is 40, so it can't be wrapped. Lines up to RFC
    5322's 998-character limit are allowed, so the body goes as plain 7bit/8bit.
    """

    def message(self, *, policy=email.policy.default):
        return super().message(policy=policy.clone(max_line_length=MAX_EMAIL_LINE_LENGTH))


class ResetPasswordForm(PasswordResetForm):
    """Django's reset form, sending ``LongLinkEmail``.

    Which users get an email is Django's rule (active, usable password, email
    matching without regard to case). The page afterwards is the same either way.
    """

    def send_mail(
        self,
        subject_template_name,
        email_template_name,
        context,
        from_email,
        to_email,
        html_email_template_name=None,
    ):
        subject = "".join(loader.render_to_string(subject_template_name, context).splitlines())
        body = loader.render_to_string(email_template_name, context)
        message = LongLinkEmail(subject, body, from_email, [to_email])
        try:
            message.send()
        except Exception:
            # As Django does: a mail failure must not show whether the email has an
            # account, so it is logged (user id only) and the page is the same.
            logger.exception(
                "Couldn't send the password reset email to user %s", context["user"].pk
            )
