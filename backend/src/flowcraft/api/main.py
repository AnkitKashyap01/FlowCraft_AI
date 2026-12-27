from contextlib import asynccontextmanager
from typing import Literal

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import sessionmaker

from flowcraft.api import ai, approvals, auth, connections, hooks, runs, workflows, workspaces
from flowcraft.api.dependencies import Db
from flowcraft.api.errors import ApiError, install_errors
from flowcraft.core.config import Settings
from flowcraft.core.logging import configure_logging
from flowcraft.db.models import Workspace
from flowcraft.db.session import database_sessions


def create_app(settings: Settings | None = None, sessions: sessionmaker | None = None) -> FastAPI:
    settings = settings or Settings()
    configure_logging(settings.log_level)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.sessions = sessions or database_sessions(settings)
        try:
            yield
        finally:
            if sessions is None:
                app.state.sessions.kw["bind"].dispose()

    app = FastAPI(title="FlowCraft AI", version="0.1.0", lifespan=lifespan)
    app.state.settings = settings
    install_errors(app)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[settings.web_origin.rstrip("/")],
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        allow_headers=["Content-Type", "X-CSRF-Token"],
    )
    app.include_router(auth.router, prefix="/api/v1")
    app.include_router(workspaces.router, prefix="/api/v1")
    app.include_router(workflows.catalog_router, prefix="/api/v1")
    app.include_router(workflows.router, prefix="/api/v1")
    app.include_router(runs.router, prefix="/api/v1")
    app.include_router(hooks.router, prefix="/api/v1")
    app.include_router(connections.router, prefix="/api/v1")
    app.include_router(approvals.router, prefix="/api/v1")
    app.include_router(ai.router, prefix="/api/v1")

    @app.get("/healthz", tags=["health"])
    def health(db: Db) -> dict[str, Literal["ok"]]:
        try:
            db.execute(select(Workspace.id).limit(1))
        except SQLAlchemyError as error:
            raise ApiError(503, "database_not_ready", "The database is not ready.") from error
        return {"status": "ok"}

    return app
