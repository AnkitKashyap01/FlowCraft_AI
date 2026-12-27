---
name: flowcraft-clean-code
description: Apply Robert C. Martin's Clean Code guidance to FlowCraft AI when writing, reviewing, or refactoring its Python backend, TypeScript React frontend, Node service, or tests.
---

# Maintain clean code in FlowCraft

1. Locate the normal entry point, its callers, and the closest tests. Identify observable contracts before changing code. In FlowCraft these include workflow JSON, API fields and errors, stored run states, connector behavior, and Temporal activity and workflow behavior.
2. Start from a passing check or identify a baseline failure. Make small changes that preserve behavior. For a behavior change or risky extraction, use a focused test at the public boundary. Review the diff for readability and run the relevant checks.
3. Name values for their workflow role. Use verbs for actions and nouns for entities. Use Python `snake_case`, JS/TS `camelCase`, and `PascalCase` for types and React components. Keep serialized names and provider vocabulary stable. Use team formatting and keep related declarations and branches in reading order.
4. Keep one responsibility and one level of abstraction per function. Extract a step when its name explains a meaningful policy or operation. Prefer direct control flow, narrow interfaces, and separate queries from mutations. Share repeated rules with the same reason to change. Use comments for constraints, lifecycle details, or intent the code cannot express clearly.
5. Keep API and provider payloads at existing boundaries. Keep graph rules independent of HTTP and persistence. Keep retries, transaction ownership, and worker coordination explicit. Preserve Temporal replay behavior when touching workflow code, including dependency calls, ordering, time, and randomness.
6. Run the relevant checks from the repository. Use `uv run --locked ruff check .`, `uv run --locked ruff format --check .`, and `uv run --locked pytest` from `backend`. Use `pnpm test` from the root. Use the existing local virtual environment and installed Node tools when the launchers are unavailable. Run targeted Playwright tests against the test stack for browser behavior changes.

For a broad audit, a concurrency change, or an interpretation of a book example, read [the chapter guide](references/chapter-guide.md). Record concrete findings, verification, and work that remains. Generated OpenAPI files follow their generator. Review legacy migrations and fixtures for their historical and compatibility role before editing them.
