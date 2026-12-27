# AI builder and Agent

The workflow dashboard can generate an editable draft from a prompt. Missing configuration remains attached to affected nodes. Complete it from node settings, then validate the same draft. In the editor, **Revise with a prompt** previews changed nodes and requires acceptance before changing the saved revision.

No language model is selected by default. Configure `LLM_PROVIDER=openai_compatible`, `LLM_BASE_URL`, `LLM_MODEL` and any required `LLM_API_KEY` in the local `.env` for a compatible endpoint. The base URL includes the API root such as `/v1`. Restart the services after editing the environment. Use `LLM_PROVIDER=fixture` for deterministic local evaluation of draft generation and basic final outputs.

The AI Agent accepts a task, mapped input, an output JSON Schema and an explicit tool list. The tool list binds each permitted action to a workspace connection. An agent can only use granted operations. For operations requiring review, the workspace approval inbox displays the exact proposed tool arguments. Assign a reviewer per tool when appropriate. Otherwise the initiating user receives the review. The connector worker checks the approved payload and uses the same write ledger as explicit connector nodes.

LangGraph checkpoints each model decision in PostgreSQL. Temporal waits for human decisions and dispatches authorized connector activities. The Agent's active model time and maximum steps are bounded. Account credentials are resolved in the connector worker and excluded from model context.

The deterministic fixture is covered by local tests for graph validity, targeted clarification, same-draft resource resolution, revision scope, tool authorization and review recovery. Candidate-provider quality, observed latency and pricing require a configured model and dedicated evaluation data. See the [LangGraph checkpointing documentation](https://docs.langchain.com/oss/python/langgraph/persistence).
