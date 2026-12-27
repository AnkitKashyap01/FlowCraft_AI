# Verification record

The local test suite checks all 32 saved node examples and all 51 connector operations. Provider contract and business-flow tests use sanitized fixtures with PostgreSQL and Temporal. The browser suite tests the workspace, canvas, execution history, JavaScript service, approvals, connection setup and AI draft editing. The [connector verification log](connectors/verification.md) records the dedicated account and endpoint checks awaiting access.

The three [business workflows](examples/workflows.json) model a scheduled sales report with approval, support routing, and parallel document processing. Automation checks also cover a workflow pinned to its published version through a worker restart and recoverable approval waits.

## Local concurrency result

| Scenario | Result |
| --- | --- |
| Runs completed | 30 across three workspaces |
| Queues exercised | Workflow, slow connector and AI |
| Measured duration | 28.61 seconds |
| Throughput | 1.05 runs per second |
| Queue delay p95 | 23.66 seconds |

These measurements come from one local fixture run and include worker and model-checkpoint initialization. Results vary by machine and worker settings.

## Backup and recovery

The application PostgreSQL backup restored into a fresh database with migration `0007_http_destinations`. The restored workflow, version and run counts were 39, 15 and 15. The [operations runbook](runbooks/operations.md) covers checking backup contents, restoring the application database, and how to recover the paired Temporal and artifact state.
