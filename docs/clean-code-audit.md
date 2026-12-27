# FlowCraft clean-code audit

This pass started from the UI revision at `91398b4`. It paired a repository-wide code inventory and baseline checks with targeted review of workflow validation, workflow imports, workspace and editor composition, connector boundaries, run recovery, the outbox relay, the Node runner, and test entry points. The [chapter guide](../.agents/skills/flowcraft-clean-code/references/chapter-guide.md) maps all 17 chapters and the appendices to the repository.

## Applied changes

| Area | Change | Contract verified |
| --- | --- | --- |
| [Graph validation](../backend/src/flowcraft/workflows/validation.py) | Separated connection checks, reachability and incoming-path analysis, split/join rules, and reference checks. | The validation report matched the previous implementation, including requirement order and fields, across 253 sample and generated graphs. |
| [Workflow import](../apps/web/src/features/workflows/workflow-file.ts) | Named the node, edge, position, and note checks and the workflow size limit. | Parsed graphs or errors matched the previous implementation for 20 cases covering wrapped and raw formats, defaults, invalid shapes, and the step limit. |
| [Repository coding instructions](../AGENTS.md) | Routed future code changes and reviews through the repository skill. | The skill passed the skill validator. |

## Findings that remain

| Area | Finding | Behavior a later change needs to preserve |
| --- | --- | --- |
| [Workflow editor](../apps/web/src/features/workflows/Editor.tsx) | One component owns draft persistence, history, selection, canvas actions, and execution controls. Canvas history uses a boolean to distinguish the first drag update from subsequent updates. | A drag should remain one undo step. Keep draft revision checks and selection resets consistent across save, reload, and import. |
| [Connector activities](../backend/src/flowcraft/connectors/activities.py) and [additional connectors](../backend/src/flowcraft/connectors/extra.py) | Long dispatch functions mix operation selection with provider requests and result handling. Changes to an individual provider have a broad surface to review. | Keep the registered activity entry point, operation names, request contracts, and retry and external-write behavior stable. |
| [Run API](../backend/src/flowcraft/api/runs.py) and [recovery](../backend/src/flowcraft/orchestration/recovery.py) | Run routes combine HTTP request handling and recovery policy. The reuse check mixes dependency ordering and compatibility decisions. | Preserve transaction ownership, workflow revision constraints, and protection against replaying uncertain writes. |
| [Outbox relay](../backend/src/flowcraft/orchestration/relay.py) | The relay uses row locks and leases to coordinate delivery. Local SQLite checks do not exercise PostgreSQL lock semantics. | Verify duplicate delivery, lease expiry, and restart handling against PostgreSQL and a dedicated Temporal server before changing coordination. |
| [Code-runner HTTP server](../services/code-runner/server.js) | The catch around request reading, JSON parsing, and execution reports all thrown errors as invalid requests. | Characterize stream, malformed body, and unexpected execution failures before changing public error responses. |

## Verification

- Ruff lint and format checks passed. The backend suite passed 125 tests and skipped seven that require a dedicated Temporal server.
- The TypeScript type check, Vite production build, and all three code-runner tests passed. Vite reported a JavaScript bundle above its 500 kB chunk warning threshold.
- Playwright and the PostgreSQL-specific integration path were outside this run. The audit records engineering findings and checks. It does not certify repository-wide compliance with subjective design heuristics.
