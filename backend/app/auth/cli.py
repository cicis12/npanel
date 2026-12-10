"""Local bootstrap only: python -m app.auth.cli bootstrap --email ... --name ..."""

import argparse
import getpass
import secrets
from datetime import timedelta

from cryptography.fernet import Fernet
from email_validator import validate_email
from sqlalchemy import delete, select, text
from sqlalchemy.orm import Session

from app.accounting.models import User
from app.auth import service
from app.auth.models import AccountToken, AuthSession, AuthThrottle, Role, UserRole
from app.auth.security import AUTH_LOCK, Settings, hash_password, now
from app.db import make_engine


def main():
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("generate-keys")
    commands.add_parser("prune-expired")
    bootstrap = commands.add_parser("bootstrap")
    bootstrap.add_argument("--email", required=True)
    bootstrap.add_argument("--name", required=True)
    args = parser.parse_args()
    if args.command == "generate-keys":
        print("AUTH_ENCRYPTION_KEY=" + Fernet.generate_key().decode())
        print("AUTH_TOKEN_PEPPER=" + secrets.token_urlsafe(48))
        return
    Settings.from_env()  # Validate required configuration before changing identity data.
    with Session(make_engine()) as db:
        db.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": AUTH_LOCK})
        if args.command == "prune-expired":
            for model, column in (
                (AuthSession, AuthSession.expires_at),
                (AccountToken, AccountToken.expires_at),
            ):
                db.execute(delete(model).where(column < now()))
            db.execute(
                delete(AuthThrottle).where(AuthThrottle.window_start < now() - timedelta(days=1))
            )
        else:
            if not args.name.strip() or len(args.name.strip()) > 200:
                parser.error("The administrator name must contain 1–200 characters")
            if db.scalar(select(UserRole.user_id).where(UserRole.role == Role.ADMIN).limit(1)):
                parser.error(
                    "An administrator already exists; use the authenticated admin interface"
                )
            email = validate_email(args.email, check_deliverability=False).normalized.lower()
            if db.scalar(select(User.id).where(User.email == email)):
                parser.error("An identity with this email already exists")
            password = getpass.getpass("Initial administrator password (15–128 characters): ")
            if password != getpass.getpass("Repeat password: "):
                parser.error("Passwords do not match")
            user = User(
                email=email,
                display_name=args.name.strip(),
                password_hash=hash_password(password),
                is_active=True,
            )
            db.add(user)
            db.flush()
            db.add(UserRole(user_id=user.id, role=Role.ADMIN))
            service.audit(db, "administrator_bootstrapped", user)
        db.commit()


if __name__ == "__main__":
    main()
