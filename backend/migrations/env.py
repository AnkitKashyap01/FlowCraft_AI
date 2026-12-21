from alembic import context

import flowcraft.ai.models  # noqa: F401
import flowcraft.approvals.models  # noqa: F401
import flowcraft.artifacts.storage  # noqa: F401
import flowcraft.connectors.destinations  # noqa: F401
import flowcraft.connectors.models  # noqa: F401
from flowcraft.core.config import Settings
from flowcraft.db.session import database_sessions
from flowcraft.orchestration.models import Base

settings = Settings()


def include_object(item, name, kind, reflected, compare_to):
    return not (
        kind == "table"
        and name
        in {"checkpoints", "checkpoint_blobs", "checkpoint_writes", "checkpoint_migrations"}
    )


if context.is_offline_mode():
    if settings.database_url is None:
        raise RuntimeError("DATABASE_URL must be configured")
    context.configure(
        url=settings.database_url.get_secret_value(),
        target_metadata=Base.metadata,
        include_object=include_object,
        literal_binds=True,
    )
    with context.begin_transaction():
        context.run_migrations()
else:
    engine = database_sessions(settings).kw["bind"]
    with engine.connect() as connection:
        context.configure(
            connection=connection, target_metadata=Base.metadata, include_object=include_object
        )
        with context.begin_transaction():
            context.run_migrations()
