"""
=========================================================
Learning Report Automation

Module:
    security.py

Purpose:
    Password hashing and JWT session tokens for the API's
    login. Kept separate from lr/api/auth.py: this module is
    the actual cryptography, auth.py is the FastAPI dependency
    wiring that uses it.

    JWT_SECRET_KEY must come from the environment (.env, never
    committed) - see .env.example. There's no fallback default:
    signing sessions with a hardcoded secret would let anyone
    who's ever read this source forge a valid login for any
    user, which defeats the point of having auth at all.

Version:
    v1.0.0

Author:
    Krishna Sharma
=========================================================
"""

import os
from datetime import datetime, timedelta, timezone

import bcrypt
import jwt

JWT_ALGORITHM = "HS256"
JWT_EXPIRY_HOURS = 24

JWT_SECRET_KEY = os.environ.get("JWT_SECRET_KEY")

if not JWT_SECRET_KEY:
    raise RuntimeError(
        "JWT_SECRET_KEY is not set. Add it to .env (see .env.example) - "
        "generate one with: python -c \"import secrets; "
        "print(secrets.token_hex(32))\""
    )


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def verify_password(password: str, password_hash: str) -> bool:

    try:
        return bcrypt.checkpw(
            password.encode("utf-8"), password_hash.encode("utf-8")
        )
    except ValueError:
        # Malformed hash - treat as "doesn't match" rather than
        # raising, so a corrupted row fails login instead of
        # 500ing.
        return False


def create_access_token(email: str) -> str:

    now = datetime.now(timezone.utc)

    payload = {
        "sub": email,
        "iat": now,
        "exp": now + timedelta(hours=JWT_EXPIRY_HOURS),
    }

    return jwt.encode(payload, JWT_SECRET_KEY, algorithm=JWT_ALGORITHM)


def decode_access_token(token: str) -> str | None:
    """
    Returns the email the token was issued to, or None if the
    token is missing, expired, or was signed with a different
    secret (tampered with, or issued by a different environment).
    """

    try:

        payload = jwt.decode(
            token, JWT_SECRET_KEY, algorithms=[JWT_ALGORITHM]
        )

        return payload.get("sub")

    except jwt.PyJWTError:

        return None
