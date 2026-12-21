from contextlib import nullcontext
from typing import TypedDict

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.graph import END, START, StateGraph
from langsmith import tracing_context
from sqlalchemy.engine import make_url

from flowcraft.ai.provider import provider_for
from flowcraft.core.config import Settings


class ReasoningState(TypedDict, total=False):
    context: dict
    decision: dict


class Reasoner:
    def __init__(self, settings: Settings):
        self.settings = settings
        url = make_url(settings.database_url.get_secret_value()) if settings.database_url else None
        self.dsn = (
            url.set(drivername="postgresql").render_as_string(hide_password=False)
            if url and url.get_backend_name() == "postgresql"
            else None
        )
        self.memory = InMemorySaver() if self.dsn is None else None
        if self.dsn:
            with PostgresSaver.from_conn_string(self.dsn) as saver:
                saver.conn.execute("SELECT pg_advisory_lock(8175261)")
                try:
                    saver.setup()
                finally:
                    saver.conn.execute("SELECT pg_advisory_unlock(8175261)")

    def decide(self, key: str, context: dict, timeout: float) -> dict:
        backend = PostgresSaver.from_conn_string(self.dsn) if self.dsn else nullcontext(self.memory)
        with backend as saver, tracing_context(enabled=False):

            def call_model(state: ReasoningState):
                return {
                    "decision": provider_for(self.settings).request(
                        "agent", state["context"], timeout
                    )
                }

            flow = StateGraph(ReasoningState)
            flow.add_node("reason", call_model)
            flow.add_edge(START, "reason")
            flow.add_edge("reason", END)
            compiled = flow.compile(checkpointer=saver)
            config = {"configurable": {"thread_id": key}}
            checkpoint = compiled.get_state(config)
            if checkpoint.values.get("decision") is not None:
                return checkpoint.values["decision"]
            if checkpoint.next:
                result = compiled.invoke(None, config)
            else:
                result = compiled.invoke({"context": context}, config)
            return result["decision"]
