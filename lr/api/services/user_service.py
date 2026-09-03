from sqlalchemy import select
from sqlalchemy.orm import Session

from lr.db import user_admin
from lr.db.models import User


class UserWriteError(Exception):
    """Wraps a bad request (never a server-side bug) - the route
    turns this into a 400/409."""


def list_users(db: Session) -> list[User]:
    return list(db.execute(select(User).order_by(User.email)).scalars().all())


def create_user(db: Session, email: str, password: str, role: str) -> User:

    user, error = user_admin.create_user(db, email, password, role=role)

    if error:
        raise UserWriteError(error)

    return user


def set_active(
    db: Session, user_id: int, is_active: bool, current_user_id: int
) -> User | None:
    """
    Returns None if user_id doesn't exist. Deliberately refuses to
    let a Super Admin deactivate their OWN account - the one
    footgun that could lock every Super Admin out at once, since
    there's no other way back in yet (no separate "break glass"
    account, no self-service recovery).
    """

    if user_id == current_user_id:
        raise UserWriteError("You can't deactivate your own account")

    user = db.get(User, user_id)

    if user is None:
        return None

    user.is_active = is_active
    db.commit()
    db.refresh(user)

    return user
