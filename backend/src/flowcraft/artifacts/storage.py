from datetime import datetime
from pathlib import Path

from sqlalchemy import DateTime, ForeignKey, String, func
from sqlalchemy.orm import Mapped, Session, mapped_column

from flowcraft.api.errors import ApiError
from flowcraft.db.models import Base, new_id

MAX_FILE_BYTES = 10 * 1024 * 1024


class Artifact(Base):
    __tablename__ = "artifacts"

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), index=True
    )
    filename: Mapped[str] = mapped_column(String(255))
    media_type: Mapped[str] = mapped_column(String(255))
    size: Mapped[int]
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ArtifactStore:
    def __init__(self, db: Session, directory: Path, workspace_id: str):
        self.db = db
        self.directory = directory
        self.workspace_id = workspace_id

    def put(self, data: bytes, filename: str, media_type: str) -> str:
        if len(data) > MAX_FILE_BYTES:
            raise ApiError(422, "artifact_too_large", "Files are limited to 10 MiB.")
        entry = Artifact(
            workspace_id=self.workspace_id,
            filename=filename[:255],
            media_type=media_type[:255],
            size=len(data),
        )
        self.db.add(entry)
        self.db.flush()
        self.directory.mkdir(parents=True, exist_ok=True)
        with (self.directory / entry.id).open("xb") as target:
            target.write(data)
        return entry.id

    def get(self, artifact_id: str) -> tuple[bytes, str]:
        entry = self.db.get(Artifact, artifact_id)
        if entry is None or entry.workspace_id != self.workspace_id:
            raise ApiError(
                404, "artifact_not_found", "The artifact is unavailable in this workspace."
            )
        with (self.directory / entry.id).open("rb") as source:
            data = source.read(MAX_FILE_BYTES + 1)
        if len(data) > MAX_FILE_BYTES or len(data) != entry.size:
            raise ApiError(409, "artifact_unreadable", "The stored artifact could not be read.")
        return data, entry.media_type
