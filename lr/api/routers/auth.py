from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, EmailStr
from sqlalchemy.orm import Session

from lr.api.dependencies import get_db
from lr.api.auth import get_current_user, CurrentUser
from lr.api.security import create_access_token
from lr.db import user_admin

router = APIRouter(prefix="/auth", tags=["auth"])


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


class LoginResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    email: str


class MeResponse(BaseModel):
    email: str


@router.post("/login", response_model=LoginResponse)
def login(request: LoginRequest, db: Session = Depends(get_db)):

    user = user_admin.authenticate(db, request.email, request.password)

    if user is None:
        raise HTTPException(
            status_code=401, detail="Invalid email or password"
        )

    return {
        "access_token": create_access_token(user.email),
        "token_type": "bearer",
        "email": user.email,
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
    return {"email": user.email}
