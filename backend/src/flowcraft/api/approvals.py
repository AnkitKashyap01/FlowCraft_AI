from datetime import datetime
from typing import Literal

from fastapi import APIRouter
from pydantic import ConfigDict, Field
from sqlalchemy import select

from flowcraft.api.dependencies import CurrentUser, Db, WriteUser
from flowcraft.api.errors import ApiError
from flowcraft.approvals.models import Approval
from flowcraft.approvals.service import expire_approval
from flowcraft.db.models import Membership, User
from flowcraft.orchestration.models import utcnow
from flowcraft.orchestration.store import TERMINAL, append_outbox, record_event, run_for
from flowcraft.workflows.schemas import Contract
from flowcraft.workspaces.access import Role, require_role

router = APIRouter(prefix="/workspaces/{workspace_id}", tags=["approvals"])


class Reviewer(Contract):
    id: str
    name: str


class ApprovalView(Contract):
    model_config = ConfigDict(from_attributes=True)
    id: str
    run_id: str
    node_id: str
    title: str
    review: dict
    status: str
    expires_at: datetime
    reviewer_user_id: str | None
    note: str | None
    decided_at: datetime | None


class Decision(Contract):
    status: Literal["approved", "rejected"]
    note: str = Field(default="", max_length=2000)


def approval_for_user(db: Db, workspace_id: str, approval_id: str, user_id: str) -> Approval:
    require_role(db, workspace_id, user_id)
    approval = db.get(Approval, approval_id)
    if (
        approval is None
        or approval.workspace_id != workspace_id
        or user_id not in approval.reviewers
    ):
        raise ApiError(404, "approval_not_found", "An assigned approval was not found.")
    return approval


@router.get("/reviewers")
def list_reviewers(workspace_id: str, principal: CurrentUser, db: Db) -> list[Reviewer]:
    require_role(db, workspace_id, principal.user.id, Role.EDITOR)
    rows = db.execute(
        select(User.id, User.name)
        .join(Membership)
        .where(
            Membership.workspace_id == workspace_id,
        )
        .order_by(User.name, User.id)
    )
    return [Reviewer(id=row.id, name=row.name) for row in rows]


@router.get("/approvals")
def list_approvals(workspace_id: str, principal: CurrentUser, db: Db) -> list[ApprovalView]:
    require_role(db, workspace_id, principal.user.id)
    pending = db.scalars(
        select(Approval)
        .where(
            Approval.workspace_id == workspace_id,
            Approval.status == "pending",
            Approval.expires_at > utcnow(),
        )
        .order_by(Approval.requested_at, Approval.id)
    )
    return [
        ApprovalView.model_validate(item) for item in pending if principal.user.id in item.reviewers
    ]


@router.get("/approvals/{approval_id}")
def get_approval(
    workspace_id: str, approval_id: str, principal: CurrentUser, db: Db
) -> ApprovalView:
    return ApprovalView.model_validate(
        approval_for_user(db, workspace_id, approval_id, principal.user.id)
    )


@router.post("/approvals/{approval_id}/decision")
def decide(
    workspace_id: str,
    approval_id: str,
    data: Decision,
    principal: WriteUser,
    db: Db,
) -> ApprovalView:
    approval = approval_for_user(db, workspace_id, approval_id, principal.user.id)
    run = run_for(db, approval.run_id, workspace_id=workspace_id, lock=True)
    approval = db.scalar(select(Approval).where(Approval.id == approval.id).with_for_update())
    db.refresh(approval)
    require_role(db, workspace_id, principal.user.id)
    if (
        approval.status == data.status
        and approval.reviewer_user_id == principal.user.id
        and approval.note == data.note
    ):
        return ApprovalView.model_validate(approval)
    if run.status in TERMINAL or run.cancel_requested:
        raise ApiError(409, "run_complete", "This run is no longer awaiting review.")
    expire_approval(db, run, approval)
    if approval.status != "pending":
        db.commit()
        raise ApiError(409, "approval_closed", "This review already has a result.")
    approval.status = data.status
    approval.note = data.note
    approval.reviewer_user_id = principal.user.id
    approval.decided_at = utcnow()
    record_event(
        db,
        run,
        "approval_decided",
        node_id=approval.node_id,
        approval_id=approval.id,
        reviewer_user_id=principal.user.id,
        decision=approval.status,
    )
    append_outbox(db, run, "approval_decision", event_key=approval.id)
    db.commit()
    return ApprovalView.model_validate(approval)
