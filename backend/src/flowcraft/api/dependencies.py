from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from hashlib import sha256
from secrets import compare_digest
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from flowcraft.api.errors import ApiError
from flowcraft.core.config import Settings
from flowcraft.db.models import LoginSession, User

COOKIE_NAME = "flowcraft_session"


def settings_for(request: Request) -> Settings:
    return request.app.state.settings


def get_db(request: Request) -> Iterator[Session]:
    with request.app.state.sessions() as db:
        yield db


Db = Annotated[Session, Depends(get_db)]
Config = Annotated[Settings, Depends(settings_for)]


def hash_token(token: str) -> str:
    return sha256(token.encode()).hexdigest()


@dataclass(frozen=True)
class Principal:
    user: User
    session: LoginSession


def get_principal(request: Request, db: Db) -> Principal:
    token = request.cookies.get(COOKIE_NAME)
    if token and len(token) == 43:
        result = db.execute(
            select(User, LoginSession)
            .join(LoginSession, User.id == LoginSession.user_id)
            .where(
                LoginSession.token_hash == hash_token(token),
                LoginSession.expires_at > datetime.now(UTC),
            )
        ).one_or_none()
        if result:
            return Principal(*result)
    raise ApiError(401, "sign_in_required", "Sign in to continue.")


CurrentUser = Annotated[Principal, Depends(get_principal)]


def require_origin(request: Request, settings: Config) -> None:
    origin = request.headers.get("origin")
    permitted = {settings.web_origin.rstrip("/"), settings.api_public_url.rstrip("/")}
    if origin is not None and origin not in permitted:
        raise ApiError(403, "origin_rejected", "Request origin is not allowed.")


def require_csrf(
    request: Request, principal: CurrentUser, _: Annotated[None, Depends(require_origin)]
) -> Principal:
    token = request.headers.get("x-csrf-token", "")
    if not compare_digest(token.encode(), principal.session.csrf_token.encode()):
        raise ApiError(403, "csrf_rejected", "The session security token is missing or invalid.")
    return principal


WriteUser = Annotated[Principal, Depends(require_csrf)]
