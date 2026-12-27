from alembic import context

import flowcraft.approvals.models  # noqa: F401
import flowcraft.artifacts.storage  # noqa: F401
import flowcraft.connectors.models  # noqa: F401
from flowcraft.core.config import Settings
from flowcraft.db.session import database_sessions
from flowcraft.orchestration.models import Base

settings = Settings()

if context.is_offline_mode():
    if settings.database_url is None:
        raise RuntimeError("DATABASE_URL must be configured")
    context.configure(
        url=settings.database_url.get_secret_value(),
        target_metadata=Base.metadata,
        literal_binds=True,
    )
    with context.begin_transaction():
        context.run_migrations()
else:
    engine = database_sessions(settings).kw["bind"]
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=Base.metadata)
        with context.begin_transaction():
            context.run_migrations()
