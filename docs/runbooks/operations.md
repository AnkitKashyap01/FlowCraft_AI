# Operations and handoff

## Start and verify

Run `python scripts/project.py start` from the repository root with Docker Compose available. The script creates local configuration, applies migrations and waits for the stack. Run `python scripts/project.py health` to verify the web app and API. The [README](../../README.md) includes the owner bootstrap and test commands.

Use [node examples](../examples/nodes.json) to inspect individual saved node configurations. The [business workflow examples](../examples/workflows.json) cover scheduled sales reporting, support routing and parallel document processing. Replace the sample account and resource IDs with IDs from your workspace before publishing a workflow. See [connector verification](../connectors/verification.md) for live account dependencies.

## Inspect and recover a run

Open the workflow's **Runs** section and select the run. The detail panel shows ordered events and redacted results. A published run keeps its version even when a draft changes. Retry through the UI after correcting configuration. For **Needs review**, verify the external outcome before starting a replacement run.

Application logs include `workflow_id`, `run_id`, and `node_id` where available. Use `docker compose logs worker-workflow worker-connectors worker-ai` to follow the three queues. The `run_started` event includes queue delay in milliseconds. Inspect `run_failed`, `provider_throttled` and approval events to distinguish execution failures, service limits and pending review.

For temporal or worker problems, check `docker compose ps` and `docker compose logs temporal temporal-init db-migrate`. Restart the relevant worker with `docker compose restart worker-workflow`, `worker-connectors` or `worker-ai`. Preserve PostgreSQL and Temporal volumes across restarts.

## Back up data

Keep application PostgreSQL, Temporal PostgreSQL, the artifacts volume and the local configuration together. Store the configuration separately with restricted access. To capture a consistent snapshot, pause new runs and stop the web, API, workers and Temporal service while retaining the database containers.

The following examples run from the repository root after creating a `backups` directory.

```sh
docker compose exec -T postgres pg_dump -U flowcraft -n public -Fc -f /tmp/flowcraft.dump flowcraft
docker compose cp postgres:/tmp/flowcraft.dump backups/flowcraft.dump
docker compose exec -T postgres-temporal pg_dump -U temporal -Fc -f /tmp/temporal.dump temporal
docker compose cp postgres-temporal:/tmp/temporal.dump backups/temporal.dump
docker compose exec -T postgres-temporal pg_dump -U temporal -Fc -f /tmp/temporal_visibility.dump temporal_visibility
docker compose cp postgres-temporal:/tmp/temporal_visibility.dump backups/temporal_visibility.dump
docker compose run --rm --no-deps --user 0 -v ./backups:/backup --entrypoint tar api -czf /backup/artifacts.tar.gz -C /var/lib/flowcraft/artifacts .
```

## Prove a restore

Use a fresh database for restore verification. This preserves the active workspace database.

```sh
docker compose exec -T postgres createdb -U flowcraft flowcraft_restore
docker compose exec -T postgres psql -U flowcraft -d flowcraft_restore -v ON_ERROR_STOP=1 -c "DROP SCHEMA public"
docker compose cp backups/flowcraft.dump postgres:/tmp/flowcraft-restore.dump
docker compose exec -T postgres pg_restore -U flowcraft --exit-on-error --no-owner -d flowcraft_restore /tmp/flowcraft-restore.dump
docker compose exec -T postgres psql -U flowcraft -d flowcraft_restore -c 'SELECT count(*) FROM workflows;'
```

For a full recovery, restore both Temporal databases into a fresh Temporal PostgreSQL instance using the Temporal account. Unpack the artifacts archive into the new artifacts volume and keep ownership writable for the application user. Set the original connection encryption key when reusing existing encrypted credentials. Before reconnecting workers, verify the database migration, owner sign-in, artifact access and a known saved run.

## Rotate local credentials

Disconnect and reconnect provider credentials in their existing connection records so workflow IDs stay stable. Pause writes before replacing the connection encryption key. Back up the old key and encrypted state, update `CONNECTION_ENCRYPTION_KEY`, restart the services and reauthorize the connections. Update `CODE_RUNNER_TOKEN` in the shared environment and recreate the workflow worker and code runner together. Update database passwords on both PostgreSQL roles and their dependent services before restarting.

To review unresolved configuration, open the node settings and run draft validation. Model, provider and resource setup requirements are shown on the affected node.
