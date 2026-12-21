from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from flowcraft.core.config import Settings


def database_sessions(settings: Settings) -> sessionmaker:
    if settings.database_url is None:
        raise RuntimeError("DATABASE_URL must be configured")
    engine = create_engine(settings.database_url.get_secret_value(), pool_pre_ping=True)
    return sessionmaker(engine, expire_on_commit=False)
