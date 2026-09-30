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
from lr.core.roles import ROLES
from lr.db.session import get_session
from lr.db.models import User
from lr.api.security import hash_password, verify_password

ALLOWED_EMAIL_DOMAIN = "nasscomfoundation.org"
MIN_PASSWORD_LENGTH = 8

# bcrypt only reads the first 72 bytes, and bcrypt 5 refuses
# anything longer with a ValueError - which surfaced as a 500 on
# POST /users (F18 in REVIEW_2026-09.md). Counted in UTF-8 bytes,
# not characters: a password of 30 non-ASCII characters can
# already be over it.
MAX_PASSWORD_BYTES = 72

_dummy_password_hash: str | None = None


def _password_error(password: str) -> str | None:

    if len(password) < MIN_PASSWORD_LENGTH:
        return f"Password must be at least {MIN_PASSWORD_LENGTH} characters"

    if len(password.encode("utf-8")) > MAX_PASSWORD_BYTES:
        return (
            f"Password must be at most {MAX_PASSWORD_BYTES} bytes "
            f"({MAX_PASSWORD_BYTES} plain letters/digits; fewer if it "
            "uses accented or non-Latin characters)"
        )

    return None


def _dummy_hash() -> str:
    """A real bcrypt hash of a random throwaway password, made
    once per process, for authenticate() to check against when
    there's no account - so an unknown email costs the same
    bcrypt time as a known one."""

    global _dummy_password_hash

    if _dummy_password_hash is None:
        _dummy_password_hash = hash_password(secrets.token_urlsafe(32))

    return _dummy_password_hash


def create_user(session, email: str, password: str, role: str = "admin"):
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

    password_error = _password_error(password)

    if password_error:
        return None, password_error

    if role not in ROLES:
        return None, f"Role must be one of: {sorted(ROLES)}"

    existing = session.execute(
        select(User).where(User.email == email)
    ).scalar_one_or_none()

    if existing is not None:
        return None, f"{email} is already registered"

    user = User(
        email=email,
        password_hash=hash_password(password),
        role=role,
        is_active=True,
    )

    session.add(user)
    session.commit()
    session.refresh(user)

    return user, None


def set_role(session, email: str, new_role: str):
    """Returns (user, error). Used to promote/demote an existing
    account - a super_admin correcting who else should be one."""

    email = email.strip().lower()

    if new_role not in ROLES:
        return None, f"Role must be one of: {sorted(ROLES)}"

    user = session.execute(
        select(User).where(User.email == email)
    ).scalar_one_or_none()

    if user is None:
        return None, f"No account for {email}"

    user.role = new_role
    session.commit()
    session.refresh(user)

    return user, None


def set_password(session, email: str, new_password: str):
    """
    Returns (user, error). For resetting a forgotten/awkward
    password without recreating the account (and losing nothing
    tied to it - there isn't much yet, but this is still the
    right operation as opposed to delete-and-recreate).
    """

    email = email.strip().lower()

    password_error = _password_error(new_password)

    if password_error:
        return None, password_error

    user = session.execute(
        select(User).where(User.email == email)
    ).scalar_one_or_none()

    if user is None:
        return None, f"No account for {email}"

    user.password_hash = hash_password(new_password)
    session.commit()
    session.refresh(user)

    return user, None


def authenticate(session, email: str, password: str) -> User | None:
    """
    Returns the User on success, None on any failure (unknown
    email, inactive account, wrong password) - deliberately not
    distinguishing which, so a login failure never reveals
    whether an email is registered.

    Every path runs exactly one bcrypt check (F18 in
    REVIEW_2026-09.md): against a dummy hash when there's no
    account, and against the real hash even for an inactive one.
    Returning early for an unknown email skipped bcrypt's ~200 ms
    and let response time reveal which emails have accounts.
    """

    email = email.strip().lower()

    user = session.execute(
        select(User).where(User.email == email)
    ).scalar_one_or_none()

    if user is None:
        verify_password(password, _dummy_hash())
        return None

    password_ok = verify_password(password, user.password_hash)

    if not user.is_active or not password_ok:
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
    create_parser.add_argument(
        "--role", choices=sorted(ROLES), default="admin"
    )

    set_password_parser = subparsers.add_parser(
        "set-password", help="Change an existing account's password"
    )
    set_password_parser.add_argument("--email", required=True)
    set_password_parser.add_argument(
        "--password", default=None, help="Omit to be prompted"
    )

    set_role_parser = subparsers.add_parser(
        "set-role", help="Promote/demote an existing account"
    )
    set_role_parser.add_argument("--email", required=True)
    set_role_parser.add_argument("--role", choices=sorted(ROLES), required=True)

    args = parser.parse_args()

    session = get_session()

    if args.command == "create":

        if args.password:
            password = args.password
        elif args.generate_password:
            password = secrets.token_urlsafe(12)
        else:
            password = getpass.getpass("Password: ")

        user, error = create_user(session, args.email, password, role=args.role)

        if error:
            Logger.error(error)
        else:
            Logger.success(f"Created {user.role} account for {user.email}")
            if args.generate_password:
                Logger.info(f"Generated password: {password}")

    elif args.command == "set-password":

        password = args.password or getpass.getpass("New password: ")

        user, error = set_password(session, args.email, password)

        if error:
            Logger.error(error)
        else:
            Logger.success(f"Password updated for {user.email}")

    elif args.command == "set-role":

        user, error = set_role(session, args.email, args.role)

        if error:
            Logger.error(error)
        else:
            Logger.success(f"{user.email} is now {user.role}")

    session.close()


if __name__ == "__main__":
    main()
