r"""Send one test email with the SMTP settings in .env, and explain the usual errors.

  .\.venv\Scripts\python.exe scripts\send_test_email.py you@example.com

Gmail: turn on 2-Step Verification for the account, create an app password (Google Account > Security >
App passwords), and put it in SMTP_PASSWORD. Your normal Gmail password does not work over SMTP.
"""
import smtplib
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from app.config import settings  # noqa: E402
from app.services import mail  # noqa: E402

if len(sys.argv) != 2 or "@" not in sys.argv[1]:
    sys.exit(__doc__)
if not mail.configured():
    sys.exit("Email is not configured: set SMTP_HOST, SMTP_USER and SMTP_PASSWORD in .env (project root).")
print(f"Sending through {settings.smtp_host}:{settings.smtp_port} as {settings.smtp_user} ...")
try:
    mail.send_email(sys.argv[1], f"{settings.app_name} test email",
                    f"This is a test email from {settings.app_name}. If you can read it, email delivery works.")
except smtplib.SMTPAuthenticationError:
    sys.exit("The server rejected the user name or password. For Gmail, SMTP_PASSWORD must be an app password "
             "(16 letters, from Google Account > Security > App passwords), not your normal password.")
except smtplib.SMTPException as exc:
    sys.exit(f"The server refused the email: {exc}")
except OSError as exc:
    sys.exit(f"Could not reach {settings.smtp_host}:{settings.smtp_port}: {exc}")
print("Sent. Check the inbox (and the spam folder) of", sys.argv[1])
