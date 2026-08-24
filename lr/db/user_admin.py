"""
=========================================================
Learning Report Automation

Module:
    user_admin.py

Purpose:
    Login account creation and authentication. Deliberately
    basic for now, matching the explicit scope this was built
    to: email + password, restricted to @nasscomfoundation.org
    addresses, no email verification. Real onboarding (an OTP
    sent to the user's Nasscom Foundation address before an
    account is usable) is planned but intentionally not built
    here yet - accounts today are created directly by whoever
    has database access (see create_user() / the CLI below),
    not through self-service signup.

Usage:
    python -m lr.db.user_admin create --email you@nasscomfoundation.org

Version:
    v1.0.0

Author:
    Krishna Sharma
=========================================================
"""

import argparse
import getpass
import secrets

from sqlalchemy import select

from lr.core.logger import Logger
from lr.db.session import get_session
from lr.db.models import User
from lr.api.security import hash_password, verify_password

ALLOWED_EMAIL_DOMAIN = "nasscomfoundation.org"


def create_user(session, email: str, password: str):
    """
    Returns (user, error) - error is None on success. Enforces
    the @nasscomfoundation.org restriction here, in code, not
    as a database constraint - it's a business rule (who's
    allowed a login) rather than a structural fact about the
    data.
    """

    email = email.strip().lower()

    if not email.endswith(f"@{ALLOWED_EMAIL_DOMAIN}"):
        return None, f"Email must be a @{ALLOWED_EMAIL_DOMAIN} address"

    existing = session.execute(
        select(User).where(User.email == email)
    ).scalar_one_or_none()

    if existing is not None:
        return None, f"{email} is already registered"

    user = User(
        email=email,
        password_hash=hash_password(password),
        is_active=True,
    )

    session.add(user)
    session.commit()
    session.refresh(user)

    return user, None


def authenticate(session, email: str, password: str) -> User | None:
    """
    Returns the User on success, None on any failure (unknown
    email, inactive account, wrong password) - deliberately not
    distinguishing which, so a login failure never reveals
    whether an email is registered.
    """

    email = email.strip().lower()

    user = session.execute(
        select(User).where(User.email == email)
    ).scalar_one_or_none()

    if user is None or not user.is_active:
        return None

    if not verify_password(password, user.password_hash):
        return None

    return user


def main():

    parser = argparse.ArgumentParser(description="User admin")
    subparsers = parser.add_subparsers(dest="command", required=True)

    create_parser = subparsers.add_parser(
        "create", help="Create a login account"
    )
    create_parser.add_argument("--email", required=True)
    create_parser.add_argument(
        "--password",
        default=None,
        help="Omit to be prompted, or to get a random generated one",
    )
    create_parser.add_argument(
        "--generate-password",
        action="store_true",
        help="Generate a random password instead of prompting",
    )

    args = parser.parse_args()

    if args.command == "create":

        if args.password:
            password = args.password
        elif args.generate_password:
            password = secrets.token_urlsafe(12)
        else:
            password = getpass.getpass("Password: ")

        session = get_session()

        user, error = create_user(session, args.email, password)

        if error:
            Logger.error(error)
        else:
            Logger.success(f"Created account for {user.email}")
            if args.generate_password:
                Logger.info(f"Generated password: {password}")

        session.close()


if __name__ == "__main__":
    main()
