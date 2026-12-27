import argparse
import asyncio
import json
from getpass import getpass
from pathlib import Path

from pydantic import ValidationError

from flowcraft.api.auth import Registration
from flowcraft.api.errors import ApiError
from flowcraft.api.main import create_app
from flowcraft.core.config import Settings
from flowcraft.core.logging import configure_logging
from flowcraft.db.session import database_sessions
from flowcraft.orchestration.startup import initialize_namespace
from flowcraft.orchestration.worker import run_worker
from flowcraft.workspaces.accounts import create_owner


def main() -> None:
    parser = argparse.ArgumentParser(prog="flowcraft")
    commands = parser.add_subparsers(dest="command", required=True)
    owner = commands.add_parser("bootstrap-owner")
    owner.add_argument("--email", required=True)
    owner.add_argument("--name", required=True)
    owner.add_argument("--workspace", required=True)
    export = commands.add_parser("export-openapi")
    export.add_argument("--output", type=Path, required=True)
    commands.add_parser("temporal-init")
    worker = commands.add_parser("worker")
    worker.add_argument("pool", choices=("workflow", "connectors", "ai"))
    args = parser.parse_args()
    settings = Settings()
    configure_logging(settings.log_level)

    if args.command == "bootstrap-owner":
        password = getpass("Owner password (at least 12 characters): ")
        if password != getpass("Confirm password: "):
            parser.error("Passwords do not match.")
        try:
            data = Registration(
                name=args.name, email=args.email, password=password, workspace_name=args.workspace
            )
            with database_sessions(settings)() as db:
                user, workspace = create_owner(db, **data.model_dump())
        except ValidationError as error:
            parser.error(str(error.errors(include_input=False)))
        except ApiError as error:
            parser.error(error.detail)
        print(f"Created owner {user.id} in workspace {workspace.id}.")
    elif args.command == "export-openapi":
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(create_app(settings).openapi(), indent=2) + "\n", "utf-8")
    elif args.command == "temporal-init":
        asyncio.run(initialize_namespace(settings))
    else:
        asyncio.run(run_worker(settings, args.pool))
