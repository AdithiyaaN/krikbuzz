from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.user import User


def bootstrap_admin(db: Session, admin_email: str) -> User:
    normalized_email = admin_email.strip().lower()
    user = db.scalar(select(User).where(User.email == normalized_email))
    if user is None:
        raise ValueError("No registered user matches the configured ADMIN_EMAIL")
    if user.role != "admin":
        user.role = "admin"
        db.commit()
        db.refresh(user)
    return user
