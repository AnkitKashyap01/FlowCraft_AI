from enum import StrEnum

from sqlalchemy.orm import Session

from flowcraft.api.errors import ApiError
from flowcraft.db.models import Membership


class Role(StrEnum):
    OWNER = "owner"
    EDITOR = "editor"
    VIEWER = "viewer"


ROLE_LEVEL = {Role.VIEWER: 0, Role.EDITOR: 1, Role.OWNER: 2}


def require_role(
    db: Session, workspace_id: str, user_id: str, minimum: Role = Role.VIEWER
) -> Membership:
    member = db.get(Membership, (workspace_id, user_id), populate_existing=True)
    if member is None:
        raise ApiError(404, "workspace_not_found", "Workspace not found.")
    if ROLE_LEVEL[Role(member.role)] < ROLE_LEVEL[minimum]:
        raise ApiError(403, "insufficient_role", "Your workspace role does not allow this action.")
    return member
