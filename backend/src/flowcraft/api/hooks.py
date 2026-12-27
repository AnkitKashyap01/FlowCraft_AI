import hmac
import re
from hashlib import sha256
from typing import Annotated

from fastapi import APIRouter, Request
from pydantic import Field, JsonValue, SecretStr, TypeAdapter, ValidationError
from sqlalchemy import select
from starlette.concurrency import run_in_threadpool

from flowcraft.api.dependencies import Config, CurrentUser, Db, WriteUser
from flowcraft.api.errors import ApiError
from flowcraft.connectors.models import Connection
from flowcraft.connectors.secrets import decrypt_secret, encrypt_secret
from flowcraft.orchestration.models import Run, Trigger
from flowcraft.orchestration.store import enqueue_run, webhook_credential
from flowcraft.workflows.models import Workflow, WorkflowVersion
from flowcraft.workflows.schemas import Contract, GraphName
from flowcraft.workspaces.access import Role, require_role

router = APIRouter(tags=["webhook triggers"])
MAX_BODY_BYTES = 128 * 1024
DELIVERY = re.compile(r"[A-Za-z0-9_-]{1,200}")
JSON_BODY = TypeAdapter(JsonValue)


class SigningCredential(Contract):
    label: GraphName
    secret: Annotated[SecretStr, Field(min_length=32, max_length=512)]


class SigningCredentialView(Contract):
    id: str
    label: str


class HookAccepted(Contract):
    run_id: str
    deduplicated: bool


@router.post("/workspaces/{workspace_id}/webhook-credentials", status_code=201)
def create_signing_credential(
    workspace_id: str,
    data: SigningCredential,
    principal: WriteUser,
    db: Db,
    settings: Config,
) -> SigningCredentialView:
    require_role(db, workspace_id, principal.user.id, Role.OWNER)
    credential = Connection(
        workspace_id=workspace_id,
        created_by=principal.user.id,
        label=data.label,
        kind="webhook_signing",
        encrypted_secret=encrypt_secret(settings, {"secret": data.secret.get_secret_value()}),
    )
    db.add(credential)
    db.commit()
    return SigningCredentialView(id=credential.id, label=credential.label)


@router.get("/workspaces/{workspace_id}/webhook-credentials")
def list_signing_credentials(
    workspace_id: str,
    principal: CurrentUser,
    db: Db,
) -> list[SigningCredentialView]:
    require_role(db, workspace_id, principal.user.id, Role.EDITOR)
    rows = db.scalars(
        select(Connection)
        .where(
            Connection.workspace_id == workspace_id,
            Connection.kind == "webhook_signing",
            Connection.disconnected_at.is_(None),
        )
        .order_by(Connection.label, Connection.id)
    )
    return [SigningCredentialView(id=credential.id, label=credential.label) for credential in rows]


def handle_hook(
    trigger_id: str, request: Request, body: bytes, db: Db, settings: Config
) -> HookAccepted:
    trigger = db.scalar(
        select(Trigger)
        .where(
            Trigger.id == trigger_id,
            Trigger.enabled.is_(True),
            Trigger.kind == "webhook_trigger",
        )
        .with_for_update()
    )
    if trigger is None:
        raise ApiError(404, "hook_not_found", "Webhook not found.")
    workflow = db.get_one(Workflow, trigger.workflow_id)
    if workflow.archived:
        raise ApiError(404, "hook_not_found", "Webhook not found.")
    credential = webhook_credential(
        db, workflow.workspace_id, trigger.config["signing_connection_id"]
    )
    if credential is None:
        raise ApiError(403, "hook_signing_unavailable", "Webhook signing is unavailable.")
    delivery_headers = request.headers.getlist(
        trigger.config.get("delivery_id_header", "X-Delivery-ID")
    )
    delivery_id = delivery_headers[0] if len(delivery_headers) == 1 else ""
    if not DELIVERY.fullmatch(delivery_id):
        raise ApiError(400, "delivery_id_required", "Provide one valid webhook delivery ID.")
    secret = decrypt_secret(settings, credential.encrypted_secret)["secret"].encode("utf-8")
    expected = (
        "sha256=" + hmac.new(secret, delivery_id.encode("ascii") + b"." + body, sha256).hexdigest()
    )
    received = request.headers.get("x-flowcraft-signature", "")
    if not hmac.compare_digest(received.encode("utf-8"), expected.encode("ascii")):
        raise ApiError(401, "invalid_signature", "Webhook signature is invalid.")
    require_role(db, workflow.workspace_id, trigger.publisher_user_id, Role.OWNER)
    existing = db.scalar(
        select(Run.id).where(Run.trigger_id == trigger.id, Run.dedup_key == delivery_id)
    )
    if existing is not None:
        return HookAccepted(run_id=existing, deduplicated=True)
    try:
        payload = JSON_BODY.validate_json(body)
    except ValidationError as error:
        raise ApiError(
            400, "invalid_webhook_json", "The webhook body must contain valid JSON."
        ) from error
    query = {key: request.query_params.getlist(key) for key in request.query_params}
    version = db.get_one(WorkflowVersion, trigger.version_id)
    run = enqueue_run(
        db,
        workflow,
        trigger.publisher_user_id,
        mode="webhook",
        graph=version.graph,
        revision=version.revision,
        version=version,
        trigger=trigger,
        dedup_key=delivery_id,
        input_data={"body": payload, "query": query, "delivery_id": delivery_id},
    )
    db.commit()
    return HookAccepted(run_id=run.id, deduplicated=False)


@router.post("/hooks/{trigger_id}", status_code=202)
async def receive_hook(trigger_id: str, request: Request, db: Db, settings: Config) -> HookAccepted:
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > MAX_BODY_BYTES:
            raise ApiError(413, "webhook_too_large", "Webhook bodies are limited to 128 KiB.")
        body.extend(chunk)
    return await run_in_threadpool(handle_hook, trigger_id, request, bytes(body), db, settings)
