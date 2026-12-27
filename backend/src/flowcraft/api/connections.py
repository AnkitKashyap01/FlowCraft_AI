from datetime import datetime, timedelta
from secrets import token_urlsafe

import httpx
from fastapi import APIRouter, Query
from fastapi.responses import RedirectResponse
from pydantic import ConfigDict
from sqlalchemy import delete, select

from flowcraft.api.dependencies import Config, CurrentUser, Db, WriteUser, hash_token
from flowcraft.api.errors import ApiError
from flowcraft.connectors.http import ProviderError
from flowcraft.connectors.models import Connection, ConnectionGrant, OAuthState
from flowcraft.connectors.oauth import Provider, exchange_code, provider_config
from flowcraft.connectors.secrets import decrypt_secret, encrypt_secret
from flowcraft.connectors.service import (
    OAUTH_KINDS,
    access_token,
    adapter_for,
    can_use,
    connection_for,
)
from flowcraft.orchestration.models import utcnow
from flowcraft.workflows.schemas import Contract, GraphName
from flowcraft.workspaces.access import Role, require_role

router = APIRouter(tags=["connections"])
WORKSPACE = "/workspaces/{workspace_id}/connections"


class ConnectionCreate(Contract):
    provider: Provider
    label: GraphName


class ConnectionView(Contract):
    model_config = ConfigDict(from_attributes=True)
    id: str
    label: str
    kind: str
    status: str
    account_label: str | None
    scopes: list[str]
    last_checked_at: datetime | None
    disconnected_at: datetime | None


class OAuthStart(Contract):
    read_only: bool = False


class OAuthRedirect(Contract):
    authorization_url: str


class GrantEdit(Contract):
    enabled: bool


class Resource(Contract):
    id: str
    name: str


class ResourcePage(Contract):
    items: list[Resource]
    next_cursor: str | None


@router.get(WORKSPACE)
def list_connections(workspace_id: str, principal: CurrentUser, db: Db) -> list[ConnectionView]:
    role = require_role(db, workspace_id, principal.user.id).role
    rows = db.scalars(
        select(Connection)
        .where(
            Connection.workspace_id == workspace_id,
            Connection.kind.in_(OAUTH_KINDS),
        )
        .order_by(Connection.label, Connection.id)
    ).all()
    return [
        ConnectionView.model_validate(connection)
        for connection in rows
        if can_use(db, connection, principal.user.id, role)
    ]


@router.post(WORKSPACE, status_code=201)
def create_connection(
    workspace_id: str,
    data: ConnectionCreate,
    principal: WriteUser,
    db: Db,
) -> ConnectionView:
    require_role(db, workspace_id, principal.user.id, Role.OWNER)
    connection = Connection(
        workspace_id=workspace_id,
        created_by=principal.user.id,
        kind=data.provider,
        label=data.label,
        encrypted_secret="",
        status="needs_setup",
    )
    db.add(connection)
    db.commit()
    return ConnectionView.model_validate(connection)


@router.post(WORKSPACE + "/{connection_id}/oauth/start")
def start_oauth(
    workspace_id: str,
    connection_id: str,
    data: OAuthStart,
    principal: WriteUser,
    db: Db,
    settings: Config,
) -> OAuthRedirect:
    require_role(db, workspace_id, principal.user.id, Role.OWNER)
    connection = connection_for(db, workspace_id, connection_id, lock=True)
    if connection.kind not in OAUTH_KINDS:
        raise ApiError(422, "unsupported_provider", "Choose Google or Microsoft OAuth.")
    config = provider_config(settings, connection.kind, read_only=data.read_only)
    state, verifier = token_urlsafe(32), token_urlsafe(64)
    with config.client() as client:
        url, _ = client.create_authorization_url(
            config.auth_url,
            state=state,
            code_verifier=verifier,
            **config.extra,
        )
    db.execute(
        delete(OAuthState).where(
            (OAuthState.expires_at <= utcnow()) | (OAuthState.connection_id == connection_id),
        )
    )
    db.add(
        OAuthState(
            digest=hash_token(state),
            connection_id=connection.id,
            session_digest=principal.session.token_hash,
            secret=encrypt_secret(settings, {"verifier": verifier}),
            read_only=data.read_only,
            expires_at=utcnow() + timedelta(minutes=10),
        )
    )
    db.commit()
    return OAuthRedirect(authorization_url=url)


@router.get("/connections/oauth/{provider}/callback", response_class=RedirectResponse)
def oauth_callback(
    provider: Provider,
    principal: CurrentUser,
    db: Db,
    settings: Config,
    state: str = Query(min_length=20, max_length=128),
    code: str | None = Query(default=None, max_length=4096),
):
    authorization = db.scalar(
        select(OAuthState)
        .where(
            OAuthState.digest == hash_token(state),
            OAuthState.expires_at > utcnow(),
            OAuthState.session_digest == principal.session.token_hash,
        )
        .with_for_update()
    )
    if authorization is None:
        raise ApiError(
            400, "invalid_oauth_state", "Restart authorization from the Connections panel."
        )
    connection = db.get_one(Connection, authorization.connection_id)
    require_role(db, connection.workspace_id, principal.user.id, Role.OWNER)
    if connection.kind != provider:
        raise ApiError(
            400, "invalid_oauth_provider", "Restart authorization for the selected provider."
        )
    workspace_id, connection_id = connection.workspace_id, connection.id
    disconnected_at = connection.disconnected_at
    read_only = authorization.read_only
    verifier = decrypt_secret(settings, authorization.secret)["verifier"]
    db.delete(authorization)
    db.commit()
    destination = settings.web_origin.rstrip("/") + "/?workspace=" + workspace_id
    if not code:
        return RedirectResponse(destination + "&connection=denied", status_code=303)

    try:
        token = exchange_code(
            provider_config(settings, provider, read_only=read_only), code, verifier
        )
        with httpx.Client(timeout=12, trust_env=False) as http:
            label = adapter_for(provider, http, token["access_token"]).test_connection()
    except (ApiError, ProviderError):
        return RedirectResponse(destination + "&connection=error", status_code=303)
    require_role(db, workspace_id, principal.user.id, Role.OWNER)
    connection = connection_for(db, workspace_id, connection_id, lock=True)
    db.refresh(connection)
    if connection.disconnected_at != disconnected_at:
        raise ApiError(409, "connection_changed", "Restart authorization for this connection.")
    connection.encrypted_secret = encrypt_secret(settings, token)
    connection.scopes = token["scopes"]
    connection.account_label = label[:320]
    connection.status = "ready"
    connection.disconnected_at = None
    connection.last_checked_at = utcnow()
    db.commit()
    return RedirectResponse(destination + "&connection=ready", status_code=303)


@router.post(WORKSPACE + "/{connection_id}/test")
def test_connection(
    workspace_id: str,
    connection_id: str,
    principal: WriteUser,
    db: Db,
    settings: Config,
) -> ConnectionView:
    role = require_role(db, workspace_id, principal.user.id, Role.EDITOR).role
    connection = connection_for(db, workspace_id, connection_id, lock=True)
    if not can_use(db, connection, principal.user.id, role):
        raise ApiError(404, "connection_not_found", "An accessible connection was not found.")
    if connection.kind not in OAUTH_KINDS:
        raise ApiError(422, "unsupported_provider", "Choose an OAuth connection.")
    connection.last_checked_at = utcnow()
    try:
        token = access_token(settings, connection)
        with httpx.Client(timeout=12, trust_env=False) as http:
            connection.account_label = adapter_for(connection.kind, http, token).test_connection()[
                :320
            ]
    except ApiError as error:
        if error.code == "connection_expired":
            connection.status = "needs_setup"
            db.commit()
        raise
    except ProviderError as error:
        if error.code == "connection_expired":
            connection.status = "needs_setup"
            db.commit()
        raise ApiError(409, error.code, error.message) from error
    db.commit()
    return ConnectionView.model_validate(connection)


@router.delete(WORKSPACE + "/{connection_id}/session", status_code=204)
def disconnect_connection(
    workspace_id: str, connection_id: str, principal: WriteUser, db: Db
) -> None:
    require_role(db, workspace_id, principal.user.id, Role.OWNER)
    connection = connection_for(db, workspace_id, connection_id, lock=True)
    connection.disconnected_at = utcnow()
    connection.encrypted_secret = ""
    connection.account_label = None
    connection.scopes = []
    connection.status = "disconnected"
    db.execute(delete(OAuthState).where(OAuthState.connection_id == connection_id))
    db.commit()


@router.put(WORKSPACE + "/{connection_id}/grants/{user_id}", status_code=204)
def set_grant(
    workspace_id: str,
    connection_id: str,
    user_id: str,
    data: GrantEdit,
    principal: WriteUser,
    db: Db,
) -> None:
    require_role(db, workspace_id, principal.user.id, Role.OWNER)
    connection_for(db, workspace_id, connection_id, lock=True)
    require_role(db, workspace_id, user_id)
    grant = db.get(ConnectionGrant, (connection_id, user_id))
    if data.enabled and grant is None:
        db.add(ConnectionGrant(connection_id=connection_id, user_id=user_id))
    if not data.enabled and grant is not None:
        db.delete(grant)
    db.commit()


@router.get(WORKSPACE + "/{connection_id}/resources")
def discover_resources(
    workspace_id: str,
    connection_id: str,
    principal: CurrentUser,
    db: Db,
    settings: Config,
    resource_type: str = Query(min_length=1, max_length=50),
    cursor: str | None = Query(default=None, max_length=4096),
    spreadsheet_id: str | None = Query(default=None, max_length=200),
    drive_id: str | None = Query(default=None, max_length=200),
    folder_id: str | None = Query(default=None, max_length=200),
    workbook_id: str | None = Query(default=None, max_length=200),
    team_id: str | None = Query(default=None, max_length=200),
    site_id: str | None = Query(default=None, max_length=200),
    query: str | None = Query(default=None, max_length=200),
) -> ResourcePage:
    role = require_role(db, workspace_id, principal.user.id, Role.EDITOR).role
    connection = connection_for(db, workspace_id, connection_id, lock=True)
    if not can_use(db, connection, principal.user.id, role):
        raise ApiError(404, "connection_not_found", "An accessible connection was not found.")
    config = {
        "spreadsheet_id": spreadsheet_id,
        "drive_id": drive_id,
        "folder_id": folder_id,
        "workbook_id": workbook_id,
        "team_id": team_id,
        "site_id": site_id,
        "query": query,
    }
    token = access_token(settings, connection)
    db.commit()
    try:
        with httpx.Client(timeout=12, trust_env=False) as http:
            result = adapter_for(connection.kind, http, token).discover_resources(
                resource_type, config, cursor
            )
        return ResourcePage.model_validate(result)
    except ProviderError as error:
        raise ApiError(409, error.code, error.message) from error
    except (KeyError, TypeError, ValueError) as error:
        raise ApiError(
            409, "malformed_provider_result", "The provider's resource list could not be read."
        ) from error
