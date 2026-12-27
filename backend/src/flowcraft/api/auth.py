from datetime import UTC, datetime, timedelta
from secrets import token_urlsafe
from typing import Annotated

from fastapi import APIRouter, Depends, Response
from pydantic import AfterValidator, BaseModel, EmailStr, Field
from sqlalchemy import delete, select

from flowcraft.api.dependencies import (
    COOKIE_NAME,
    Config,
    CurrentUser,
    Db,
    Principal,
    WriteUser,
    hash_token,
    require_origin,
)
from flowcraft.api.errors import ApiError
from flowcraft.db.models import LoginSession, User
from flowcraft.workspaces.accounts import create_owner, dummy_password_hash, passwords

router = APIRouter(prefix="/auth", tags=["authentication"])


def strip_name(value: str) -> str:
    result = value.strip()
    if not result:
        raise ValueError("Name cannot be blank")
    return result


Name = Annotated[str, Field(min_length=1, max_length=120), AfterValidator(strip_name)]


class Login(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=256)


class Registration(Login):
    password: str = Field(min_length=12, max_length=256)
    name: Name
    workspace_name: Name


class CreatedOwner(BaseModel):
    user_id: str
    workspace_id: str


class SessionView(BaseModel):
    user_id: str
    name: str
    email: str
    expires_at: datetime
    csrf_token: str


def session_view(principal: Principal) -> SessionView:
    return SessionView(
        user_id=principal.user.id,
        name=principal.user.name,
        email=principal.user.email,
        expires_at=principal.session.expires_at,
        csrf_token=principal.session.csrf_token,
    )


@router.post("/register", status_code=201, dependencies=[Depends(require_origin)])
def register(data: Registration, db: Db) -> CreatedOwner:
    user, workspace = create_owner(db, **data.model_dump())
    return CreatedOwner(user_id=user.id, workspace_id=workspace.id)


@router.post("/login", dependencies=[Depends(require_origin)])
def login(data: Login, response: Response, db: Db, settings: Config) -> SessionView:
    user = db.scalar(select(User).where(User.email == data.email.casefold()))
    valid = passwords.verify(data.password, user.password_hash if user else dummy_password_hash)
    if not valid or user is None:
        raise ApiError(401, "invalid_credentials", "Email or password is incorrect.")

    now = datetime.now(UTC)
    lifetime = timedelta(hours=settings.session_hours)
    token = token_urlsafe(32)
    session = LoginSession(
        user_id=user.id,
        token_hash=hash_token(token),
        csrf_token=token_urlsafe(32),
        expires_at=now + lifetime,
    )
    db.execute(delete(LoginSession).where(LoginSession.expires_at <= now))
    db.add(session)
    db.commit()
    response.set_cookie(
        COOKIE_NAME,
        token,
        max_age=int(lifetime.total_seconds()),
        httponly=True,
        secure=settings.secure_cookies,
        samesite="lax",
        path="/api/v1",
    )
    response.headers["Cache-Control"] = "no-store"
    return session_view(Principal(user, session))


@router.get("/session")
def current_session(principal: CurrentUser, response: Response) -> SessionView:
    response.headers["Cache-Control"] = "no-store"
    return session_view(principal)


@router.delete("/session", status_code=204)
def logout(principal: WriteUser, db: Db, settings: Config) -> Response:
    db.delete(principal.session)
    db.commit()
    response = Response(status_code=204, headers={"Cache-Control": "no-store"})
    response.delete_cookie(
        COOKIE_NAME, path="/api/v1", httponly=True, secure=settings.secure_cookies
    )
    return response
