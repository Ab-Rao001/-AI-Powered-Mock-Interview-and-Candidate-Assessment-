r"""Grant (or with --revoke, remove) administrator access for an existing, verified account.

  .\.venv\Scripts\python.exe scripts\make_admin.py person@example.com
  .\.venv\Scripts\python.exe scripts\make_admin.py person@example.com --revoke

Admin access is deliberately not grantable from the web app's sign-up flow.
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from app.database import SessionLocal  # noqa: E402
from app.models import AuditEvent, User  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("email")
    parser.add_argument("--revoke", action="store_true")
    args = parser.parse_args()
    db = SessionLocal()
    try:
        user = db.query(User).filter(User.email == args.email.strip().lower()).first()
        if not user:
            sys.exit("No account with that email. Register in the app first.")
        if not user.email_verified:
            sys.exit("Verify the account's email first.")
        user.is_admin = not args.revoke
        db.add(AuditEvent(actor_email="command line", action="user.update", target_type="user", target_id=user.id,
                          detail=json.dumps({"email": user.email, "is_admin": user.is_admin, "via": "scripts/make_admin.py"})))
        db.commit()
        print(f"{user.email} is {'now an administrator' if user.is_admin else 'no longer an administrator'}.")
    finally:
        db.close()


if __name__ == "__main__":
    main()
