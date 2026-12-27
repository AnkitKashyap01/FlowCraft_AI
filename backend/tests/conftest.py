import os
from pathlib import Path
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from flowcraft.api.main import create_app
from flowcraft.core.config import Settings
from flowcraft.db.session import database_sessions


@pytest.fixture
def sessions(tmp_path, monkeypatch):
    postgres = os.environ.get("FLOWCRAFT_TEST_DATABASE_URL")
    if postgres:
        base_url = make_url(postgres)
        admin = create_engine(base_url)
        schema = "test_" + uuid4().hex
        with admin.begin() as connection:
            connection.execute(text(f"CREATE SCHEMA {schema}"))
        url = base_url.update_query_dict({"options": f"-csearch_path={schema}"}).render_as_string(
            hide_password=False
        )
    else:
        url = f"sqlite:///{tmp_path / 'workspace.db'}"
    monkeypatch.setenv("DATABASE_URL", url)
    config = Config(Path(__file__).resolve().parents[1] / "alembic.ini")
    command.upgrade(config, "head")
    factory = database_sessions(Settings(app_env="test"))
    try:
        yield factory
    finally:
        factory.kw["bind"].dispose()
        if postgres:
            with admin.begin() as connection:
                connection.execute(text(f"DROP SCHEMA {schema} CASCADE"))
            admin.dispose()


@pytest.fixture
def app(sessions):
    return create_app(
        Settings(app_env="test", connection_encryption_key=Fernet.generate_key().decode()), sessions
    )


@pytest.fixture
def client(app):
    with TestClient(app) as test_client:
        yield test_client
