from time import time

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from flowcraft.api.errors import ApiError
from flowcraft.connectors.google import GoogleAdapter
from flowcraft.connectors.http import ProviderError, ProviderHTTP
from flowcraft.connectors.microsoft import MicrosoftAdapter
from flowcraft.connectors.models import Connection, ConnectionGrant
from flowcraft.connectors.oauth import has_scope, provider_config, refresh
from flowcraft.connectors.secrets import decrypt_secret, encrypt_secret
from flowcraft.core.config import Settings
from flowcraft.workflows.operation import Operation
from flowcraft.workflows.schemas import Node, Requirement
from flowcraft.workspaces.access import Role, require_role

OAUTH_KINDS = {"google", "microsoft"}


def connection_for(db: Session, workspace_id: str, connection_id: str, *, lock=False) -> Connection:
    statement = select(Connection).where(
        Connection.id == connection_id,
        Connection.workspace_id == workspace_id,
    )
    if lock:
        statement = statement.with_for_update()
    connection = db.scalar(statement)
    if connection is None:
        raise ApiError(404, "connection_not_found", "An accessible connection was not found.")
    return connection


def can_use(db: Session, connection: Connection, user_id: str, role: str | None = None) -> bool:
    role = role if role is not None else require_role(db, connection.workspace_id, user_id).role
    return role == Role.OWNER or (
        role == Role.EDITOR and db.get(ConnectionGrant, (connection.id, user_id)) is not None
    )


def binding_check(
    db: Session,
    workspace_id: str,
    node: Node,
    operation: Operation,
    user_id: str | None,
) -> list[Requirement] | None:
    if operation.credential not in OAUTH_KINDS:
        return None
    connection = db.get(Connection, node.connection_id) if node.connection_id else None
    code = "connection_required"
    message = f"Select an accessible {operation.credential.title()} connection."
    if (
        connection is not None
        and connection.workspace_id == workspace_id
        and connection.kind == operation.credential
    ):
        if user_id is not None and not can_use(db, connection, user_id):
            code = "connection_access_denied"
            message = "Ask an owner to share access to this connection."
        elif connection.disconnected_at is not None or connection.status != "ready":
            code = "connection_needs_setup"
            message = "Reconnect this account before running the workflow."
        elif not has_scope(
            connection.kind,
            connection.scopes,
            node.type,
            operation.name or "",
            writes=operation.access == "write",
        ):
            code = "connection_permission_required"
            message = "Reauthorize this connection with permission for the selected operation."
        else:
            return []
    return [Requirement(code=code, node_id=node.id, field="connection_id", message=message)]


def access_token(settings: Settings, connection: Connection, *, force_refresh=False) -> str:
    if connection.disconnected_at is not None or connection.status != "ready":
        raise ApiError(409, "connection_needs_setup", "Authorize this connection before use.")
    credentials = decrypt_secret(settings, connection.encrypted_secret)
    if force_refresh or credentials["expires_at"] <= time() + 30:
        config = provider_config(settings, connection.kind)
        credentials = refresh(config, credentials)
        connection.encrypted_secret = encrypt_secret(settings, credentials)
        connection.scopes = credentials["scopes"]
    return credentials["access_token"]


def adapter_for(kind: str, client: httpx.Client, token: str, *, writes=False):
    http = ProviderHTTP(client, token, writes=writes)
    if kind == "google":
        return GoogleAdapter(http)
    if kind == "microsoft":
        return MicrosoftAdapter(http)
    raise ProviderError("unsupported_provider", "This connection type is unavailable.")
