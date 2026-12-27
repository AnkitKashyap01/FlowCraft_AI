# FlowCraft AI

FlowCraft AI is a local-first visual workflow automation project. Sign in to a workspace to build, validate and publish a workflow from the React Flow canvas.

## Local startup

Install Docker with the Compose plugin and Python 3.12 or later.

```sh
python scripts/project.py start
python scripts/project.py health
docker compose exec api flowcraft bootstrap-owner --name "Workspace Owner" --email owner@example.com --workspace "Operations"
```

Open [FlowCraft AI](http://localhost:5173) and sign in with the owner credentials. The bootstrap command prompts for the password. You can also create a workspace and account from the browser. To add a member, have them register an account, then add their email and role in Members. An owner can manage membership. An editor or viewer can access only workspaces where they are a member.

The startup script fills blank local credentials in `.env` and preserves existing values. The API listens on loopback port 8000, and interactive API documentation is at [the local docs page](http://localhost:8000/docs).

## Development checks

Install [uv](https://docs.astral.sh/uv/), Node.js 24 and pnpm 10.28.2.

```sh
uv sync --project backend --locked
pnpm install --frozen-lockfile
python scripts/project.py test
python scripts/project.py openapi
pnpm --filter @flowcraft/web exec playwright install chromium
pnpm --filter @flowcraft/web test:e2e
```

Run Playwright against a local stack. The browser test creates a workspace in the target database. The API tests run Alembic on temporary SQLite databases by default. Set `FLOWCRAFT_TEST_DATABASE_URL` to a PostgreSQL test database to run the same tests in isolated schemas on PostgreSQL.

Read the [architecture notes](docs/architecture.md) for service boundaries and the [trigger runbook](docs/runbooks/trigger-execution.md) for manual, scheduled and webhook runs.

Connect dedicated test accounts using the [Google Workspace](docs/connectors/google-workspace.md) and [Microsoft 365](docs/connectors/microsoft-365.md) guides. Live connection checks are tracked in [connector verification](docs/connectors/verification.md).

The [control and approval runbook](docs/runbooks/controls-and-approvals.md) covers waits, reusable child workflows, JavaScript transformations and approval routing.

See the [AI builder runbook](docs/runbooks/ai-builder.md) to configure a provider or use the deterministic fixture.

See [additional connector setup](docs/connectors/additional-services.md) for Slack, Notion, GitHub, Jira, Trello, Discord, HTTP and SMTP.

Use the [operations runbook](docs/runbooks/operations.md) for representative workflows, recovery, backups and credential rotation.
