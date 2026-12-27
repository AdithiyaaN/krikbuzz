from fastapi import APIRouter, HTTPException, Request, status
from sqlalchemy import delete, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.dependencies import CurrentUser
from app.models.user import User, WebSocketTicket
from app.schemas.auth import (
    ContractUserProfile,
    LoginRequest,
    LoginResponse,
    LogoutResponse,
    SignupRequest,
    SignupResponse,
    TokenResponse,
    UserCreate,
    UserProfile,
)
from app.services.auth import create_access_token, hash_password, verify_password

router = APIRouter(prefix="/auth", tags=["authentication"])


def _create_user(db: Session, *, username: str, email: str, password: str) -> User:
    existing = db.scalar(select(User).where((User.email == email) | (User.username == username)))
    if existing is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Username or email already registered")
    user = User(username=username, email=email, hashed_password=hash_password(password), role="user")
    db.add(user)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Username or email already registered",
        ) from None
    db.refresh(user)
    return user


def _contract_user(user: User) -> ContractUserProfile:
    return ContractUserProfile(
        id=user.id,
        name=user.username,
        username=user.username,
        email=user.email,
        role="admin" if user.role == "admin" else "fan",
        is_active=user.is_active,
        created_at=user.created_at,
        updated_at=user.updated_at,
    )


@router.post("/ws-ticket", status_code=status.HTTP_201_CREATED)
async def create_ws_ticket(request: Request, current_user: CurrentUser) -> dict[str, object]:
    def operation(db: Session):
        from app.services.websocket import issue_ticket

        return issue_ticket(db, current_user)

    return await request.app.state.database.session(operation)


@router.post("/register", response_model=TokenResponse, status_code=status.HTTP_201_CREATED)
async def register(payload: UserCreate, request: Request) -> TokenResponse:
    def operation(db: Session):
        user = _create_user(db, username=payload.username, email=str(payload.email), password=payload.password)
        token = create_access_token(user, request.app.state.settings)
        return TokenResponse(access_token=token, user=UserProfile.model_validate(user))

    return await request.app.state.database.session(operation)


@router.post("/signup", response_model=SignupResponse, status_code=status.HTTP_201_CREATED)
async def signup(payload: SignupRequest, request: Request) -> SignupResponse:
    def operation(db: Session):
        user = _create_user(db, username=payload.name, email=str(payload.email), password=payload.password)
        token = create_access_token(user, request.app.state.settings)
        return SignupResponse(token=token, user=_contract_user(user))

    return await request.app.state.database.session(operation)


@router.post("/login", response_model=LoginResponse)
async def login(payload: LoginRequest, request: Request) -> LoginResponse:
    def operation(db: Session):
        user = db.scalar(select(User).where(User.email == str(payload.email)))
        if user is None or not verify_password(payload.password, user.hashed_password):
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid email or password")
        if not user.is_active:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid email or password")
        token = create_access_token(user, request.app.state.settings)
        return LoginResponse(token=token, access_token=token, user=_contract_user(user))

    return await request.app.state.database.session(operation)


@router.get("/me", response_model=UserProfile)
def me(current_user: CurrentUser) -> UserProfile:
    return UserProfile.model_validate(current_user)


@router.post("/logout", response_model=LogoutResponse)
async def logout(request: Request, current_user: CurrentUser) -> LogoutResponse:
    def revoke(db: Session):
        db.execute(
            update(User)
            .where(User.id == current_user.id)
            .values(token_version=User.token_version + 1)
        )
        db.execute(delete(WebSocketTicket).where(WebSocketTicket.user_id == current_user.id))
        db.commit()

    await request.app.state.database.session(revoke)
    manager = getattr(request.app.state, "websocket_manager", None)
    if manager is not None:
        await manager.disconnect_user(current_user.id)
    return LogoutResponse()
