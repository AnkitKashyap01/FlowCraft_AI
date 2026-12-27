from secrets import token_urlsafe

from pwdlib import PasswordHash
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from flowcraft.api.errors import ApiError
from flowcraft.db.models import Membership, User, Workspace
from flowcraft.workspaces.access import Role

passwords = PasswordHash.recommended()
dummy_password_hash = passwords.hash(token_urlsafe(32))


def create_owner(
    db: Session, *, name: str, email: str, password: str, workspace_name: str
) -> tuple[User, Workspace]:
    user = User(name=name, email=email.casefold(), password_hash=passwords.hash(password))
    workspace = Workspace(name=workspace_name)
    db.add_all([user, workspace])
    try:
        db.flush()
        db.add(Membership(workspace_id=workspace.id, user_id=user.id, role=Role.OWNER))
        db.commit()
    except IntegrityError as error:
        db.rollback()
        raise ApiError(
            409, "account_exists", "An account already exists for this email."
        ) from error
    return user, workspace
