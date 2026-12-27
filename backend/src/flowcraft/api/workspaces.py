from fastapi import APIRouter
from pydantic import BaseModel, EmailStr
from sqlalchemy import func, select

from flowcraft.api.dependencies import CurrentUser, Db, WriteUser
from flowcraft.api.errors import ApiError
from flowcraft.db.models import Membership, User, Workspace
from flowcraft.workspaces.access import Role, require_role

router = APIRouter(prefix="/workspaces", tags=["workspaces"])


class WorkspaceView(BaseModel):
    id: str
    name: str
    role: Role


class MemberView(BaseModel):
    user_id: str
    name: str
    email: str
    role: Role


class MemberUpdate(BaseModel):
    email: EmailStr
    role: Role


@router.get("")
def list_workspaces(principal: CurrentUser, db: Db) -> list[WorkspaceView]:
    rows = db.execute(
        select(Workspace, Membership.role)
        .join(Membership)
        .where(Membership.user_id == principal.user.id)
        .order_by(Workspace.name, Workspace.id)
    )
    return [
        WorkspaceView(id=workspace.id, name=workspace.name, role=role) for workspace, role in rows
    ]


@router.get("/{workspace_id}")
def get_workspace(workspace_id: str, principal: CurrentUser, db: Db) -> WorkspaceView:
    member = require_role(db, workspace_id, principal.user.id)
    workspace = db.get_one(Workspace, workspace_id)
    return WorkspaceView(id=workspace.id, name=workspace.name, role=member.role)


@router.get("/{workspace_id}/members")
def list_members(workspace_id: str, principal: CurrentUser, db: Db) -> list[MemberView]:
    require_role(db, workspace_id, principal.user.id, Role.OWNER)
    rows = db.execute(
        select(User, Membership.role)
        .join(Membership)
        .where(Membership.workspace_id == workspace_id)
        .order_by(User.name, User.id)
    )
    return [
        MemberView(user_id=user.id, name=user.name, email=user.email, role=role)
        for user, role in rows
    ]


def lock_memberships(db: Db, workspace_id: str, user_id: str) -> None:
    require_role(db, workspace_id, user_id, Role.OWNER)
    db.execute(select(Workspace.id).where(Workspace.id == workspace_id).with_for_update()).one()
    require_role(db, workspace_id, user_id, Role.OWNER)


def guard_final_owner(db: Db, membership: Membership) -> None:
    if membership.role != Role.OWNER:
        return
    owners = db.scalar(
        select(func.count())
        .select_from(Membership)
        .where(Membership.workspace_id == membership.workspace_id, Membership.role == Role.OWNER)
    )
    if owners == 1:
        raise ApiError(409, "last_owner", "A workspace must retain at least one owner.")


@router.put("/{workspace_id}/members")
def save_member(workspace_id: str, data: MemberUpdate, principal: WriteUser, db: Db) -> MemberView:
    lock_memberships(db, workspace_id, principal.user.id)
    user = db.scalar(select(User).where(User.email == data.email.casefold()))
    if user is None:
        raise ApiError(404, "account_not_found", "The member must register an account first.")
    membership = db.get(Membership, (workspace_id, user.id))
    if membership is None:
        db.add(Membership(workspace_id=workspace_id, user_id=user.id, role=data.role))
    else:
        if data.role != Role.OWNER:
            guard_final_owner(db, membership)
        membership.role = data.role
    db.commit()
    return MemberView(user_id=user.id, name=user.name, email=user.email, role=data.role)


@router.delete("/{workspace_id}/members/{user_id}", status_code=204)
def remove_member(workspace_id: str, user_id: str, principal: WriteUser, db: Db) -> None:
    lock_memberships(db, workspace_id, principal.user.id)
    membership = db.get(Membership, (workspace_id, user_id))
    if membership:
        guard_final_owner(db, membership)
        db.delete(membership)
        db.commit()
