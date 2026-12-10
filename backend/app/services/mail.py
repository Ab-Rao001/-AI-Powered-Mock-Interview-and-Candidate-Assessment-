import logging
import smtplib
from email.message import EmailMessage

from app.config import settings

logger = logging.getLogger(__name__)


def configured() -> bool:
    """An SMTP server is set, with a password whenever a user name is (Gmail and most providers require both)."""
    return bool(settings.smtp_host) and (not settings.smtp_user or bool(settings.smtp_password))


def send_email(to: str, subject: str, body: str) -> bool:
    """Send one plain-text email. False when email is not configured; raises when the server refuses it."""
    if not configured():
        return False
    message = EmailMessage()
    message["Subject"] = subject
    message["From"] = settings.smtp_from
    message["To"] = to
    message.set_content(body)
    try:
        with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=20) as smtp:
            smtp.starttls()
            if settings.smtp_user:
                smtp.login(settings.smtp_user, settings.smtp_password)
            smtp.send_message(message)
    except (smtplib.SMTPException, OSError) as exc:
        # Never log the message or the address: they are personal data.
        logger.warning("Sending email through %s failed: %s", settings.smtp_host, type(exc).__name__)
        raise
    return True
