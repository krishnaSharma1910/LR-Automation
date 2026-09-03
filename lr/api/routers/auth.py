from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, EmailStr
from sqlalchemy.orm import Session

from lr.api.dependencies import get_db
from lr.api.auth import get_current_user, CurrentUser, roles_for
from lr.api.security import create_access_token
from lr.api.rate_limit import (
    check_login_rate_limit,
    record_failed_login,
    clear_login_attempts,
)
from lr.db import user_admin

router = APIRouter(prefix="/auth", tags=["auth"])


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


class LoginResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    email: str
    roles: list[str]


class MeResponse(BaseModel):
    email: str
    roles: list[str]


@router.post("/login", response_model=LoginResponse)
def login(request: Request, body: LoginRequest, db: Session = Depends(get_db)):
    """
    Two kinds of failure get different treatment on purpose:

    - Wrong domain (not @nasscomfoundation.org): safe to say so
      explicitly - that's a fact about the input, not about
      whether any particular account exists.

    - Everything else (unknown email, wrong password, disabled
      account) - always the same generic message. Distinguishing
      "wrong password" from "no such account" is a classic way a
      login form leaks which emails are registered; OWASP
      recommends against it, and it's not worth trading away for
      marginally friendlier error text.
    """

    check_login_rate_limit(request)

    email = body.email.strip().lower()

    if not email.endswith(f"@{user_admin.ALLOWED_EMAIL_DOMAIN}"):
        raise HTTPException(
            status_code=400,
            detail=f"Only @{user_admin.ALLOWED_EMAIL_DOMAIN} accounts can sign in",
        )

    user = user_admin.authenticate(db, email, body.password)

    if user is None:
        record_failed_login(request)
        raise HTTPException(
            status_code=401, detail="That email or password isn't right"
        )

    clear_login_attempts(request)

    return {
        "access_token": create_access_token(user.email),
        "token_type": "bearer",
        "email": user.email,
        "roles": sorted(roles_for(user.role)),
    }


@router.post("/logout")
def logout(user: CurrentUser = Depends(get_current_user)):
    """
    JWTs are stateless, so there's nothing server-side to
    invalidate yet - "logging out" is the frontend discarding
    its token. This endpoint mainly confirms the token was valid
    when the user clicked logout, and gives the frontend a clean
    call to make. A real token blocklist (so a stolen token could
    be revoked before it expires) isn't built yet - worth adding
    before this is more than a testing setup.
    """

    return {"detail": "Logged out"}


@router.get("/me", response_model=MeResponse)
def me(user: CurrentUser = Depends(get_current_user)):
    return {"email": user.email, "roles": sorted(user.roles)}
