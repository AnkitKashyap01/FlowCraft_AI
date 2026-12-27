# FlowCraft AI architecture

The Vite web app calls FastAPI under `/api/v1`. The application stores workspace data in PostgreSQL and uses Alembic for schema changes. Temporal uses a separate PostgreSQL instance and account. Application and Temporal data and artifacts are persisted in Compose volumes.

Authentication uses an HTTP-only session cookie and server-side expiration. Authenticated writes require the session's CSRF token. Membership is checked against the workspace for each authorized operation. Account secrets are server-side settings. The web image accepts the public API base URL at build time.

The workflow, connector and AI worker services have independent lifecycle entry points. The first phase provisions their namespace. Execution handlers and task queues arrive with the runtime. The code-runner service has an internal network and a health route. Execution is added with the Code node.
