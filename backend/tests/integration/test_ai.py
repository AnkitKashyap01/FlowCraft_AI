import asyncio
import os
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import httpx
import pytest
from temporalio.client import Client
from temporalio.worker import Worker
from test_connection_workflows import create_connected, edge, node, queue_workflow
from test_workflow_drafts import create_account

from flowcraft.ai.activities import AgentActivities
from flowcraft.connectors.activities import ConnectorActivities
from flowcraft.orchestration.activities import RunActivities
from flowcraft.orchestration.controls import ControlActivities
from flowcraft.orchestration.interpreter import Interpreter
from flowcraft.orchestration.relay import claim, deliver
from flowcraft.orchestration.wire import StepRequest

OUTPUT = {
    "type": "object",
    "properties": {"summary": {"type": "string"}},
    "required": ["summary"],
    "additionalProperties": False,
}


def enable_fixture(app, monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "fixture")
    app.state.settings = app.state.settings.model_copy(update={"llm_provider": "fixture"})


def test_prompt_generation_resolution_and_revision(client, app, sessions, monkeypatch):
    workspace, headers = create_account(client, "builder-owner")
    base = f"/api/v1/workspaces/{workspace}"
    prompt = {"prompt": "Read the Sales spreadsheet each weekday at 9 a.m. IST"}
    app.state.settings = app.state.settings.model_copy(update={"llm_provider": None})
    missing = client.post(base + "/ai/generate", headers=headers, json=prompt)
    assert missing.status_code == 503
    assert missing.json()["code"] == "llm_needs_setup"
    enable_fixture(app, monkeypatch)
    proposed = client.post(base + "/ai/generate", headers=headers, json=prompt)
    assert proposed.status_code == 201, proposed.text
    result = proposed.json()
    assert result["clarification"] == "Which spreadsheet should this workflow read?"
    draft = result["workflow"]
    assert not draft["validation"]["ready"]
    assert {item["field"] for item in draft["validation"]["requirements"]} == {
        "spreadsheet_id",
        "connection_id",
    }

    connection = create_connected(
        sessions, app.state.settings, workspace, "google", "Fixture Google"
    )
    path = base + "/workflows/" + draft["id"]
    for index, (field, value) in enumerate(
        [("connection_id", connection), ("spreadsheet_id", "sales-book")], 1
    ):
        response = client.post(
            path + "/ai/resolve",
            headers=headers,
            json={
                "expected_revision": index,
                "node_id": "read_rows",
                "field": field,
                "value": value,
            },
        )
        assert response.status_code == 200, response.text
    repaired = response.json()
    assert repaired["id"] == draft["id"]
    assert repaired["validation"]["ready"]

    proposal = client.post(
        path + "/ai/revise",
        headers=headers,
        json={
            "prompt": "Run this on Mondays only.",
            "expected_revision": repaired["revision"],
        },
    ).json()
    assert proposal["changed_node_ids"] == ["start"]
    assert proposal["graph"]["nodes"][0]["config"]["cron"] == "0 9 * * 1"
    assert proposal["graph"]["nodes"][1:] == repaired["graph"]["nodes"][1:]
    assert proposal["graph"]["edges"] == repaired["graph"]["edges"]
    assert client.get(path).json()["graph"] == repaired["graph"]
    applied = client.patch(
        path,
        headers=headers,
        json={
            "expected_revision": proposal["expected_revision"],
            "graph": proposal["graph"],
        },
    )
    assert applied.status_code == 200
    assert applied.json()["graph"]["nodes"] == proposal["graph"]["nodes"]


def test_generate_normalizes_agent_output_field_list(client, app, monkeypatch):
    workspace, headers = create_account(client, "agent-schema")
    enable_fixture(app, monkeypatch)
    names = ["to", "subject", "text", "html"]

    class Provider:
        def request(self, job, context, timeout):
            return {
                "name": "Invitation draft",
                "graph": {
                    "nodes": [
                        node("start", "manual_trigger"),
                        node(
                            "agent",
                            "ai_agent",
                            task="Draft the invitation",
                            input={},
                            tools=[],
                            output_schema=[{"name": name, "type": "string"} for name in names],
                        ),
                    ],
                    "edges": [edge("start", "agent")],
                },
            }

    monkeypatch.setattr("flowcraft.api.ai.provider_for", lambda _: Provider())
    response = client.post(
        f"/api/v1/workspaces/{workspace}/ai/generate",
        headers=headers,
        json={"prompt": "Draft an invitation with an HTML poster"},
    )
    assert response.status_code == 201, response.text
    workflow = response.json()["workflow"]
    assert workflow["validation"]["ready"]
    assert workflow["graph"]["nodes"][1]["config"]["output_schema"] == {
        "type": "object",
        "properties": {name: {"type": "string"} for name in names},
        "required": names,
        "additionalProperties": False,
    }


def test_agent_rejects_ungranted_tool(client, app, sessions, monkeypatch):
    workspace, headers = create_account(client, "agent-ungranted")
    enable_fixture(app, monkeypatch)
    run_id = queue_workflow(
        client,
        workspace,
        headers,
        [
            node("start", "manual_trigger"),
            node("agent", "ai_agent", task="Summarize", input={}, output_schema=OUTPUT, tools=[]),
        ],
        [edge("start", "agent")],
    )

    class Provider:
        def request(self, job, context, timeout):
            return {
                "tool": {
                    "node_type": "gmail",
                    "operation": "send_email",
                    "connection_id": "unknown",
                    "config": {},
                }
            }

    monkeypatch.setattr("flowcraft.ai.reasoning.provider_for", lambda _: Provider())
    agent = AgentActivities(sessions, app.state.settings)
    runtime = RunActivities(sessions, app.state.settings)
    runtime.plan(run_id)
    runtime.step(StepRequest(run_id, "start", []))
    outcome = agent.step(StepRequest(run_id, "agent", ["start"]))
    assert outcome.port == "error"
    detail = client.get(f"/api/v1/workspaces/{workspace}/runs/{run_id}").json()
    assert detail["nodes"][-1]["error"]["code"] == "ai_tool_not_allowed"


def test_agent_composes_email_from_bare_structured_output(client, app, sessions, monkeypatch):
    workspace, headers = create_account(client, "agent-email-draft")
    enable_fixture(app, monkeypatch)
    email = {"subject": "Cricket Cup", "text": "Reply to join us."}
    poster = "<p>New Year Cricket Cup 2027</p>"
    schema = {
        "type": "object",
        "properties": {name: {"type": "string"} for name in email},
        "required": list(email),
        "additionalProperties": False,
    }
    run_id = queue_workflow(
        client,
        workspace,
        headers,
        [
            node("start", "manual_trigger"),
            node("agent", "ai_agent", task="Draft an invitation", input={}, output_schema=schema),
            node(
                "compose",
                "set_fields",
                mode="replace",
                fields={
                    "subject": {"$ref": "agent.subject"},
                    "text": {"$ref": "agent.text"},
                    "html": poster,
                },
            ),
        ],
        [edge("start", "agent"), edge("agent", "compose")],
    )

    class Provider:
        def request(self, job, context, timeout):
            return email

    monkeypatch.setattr("flowcraft.ai.reasoning.provider_for", lambda _: Provider())
    runtime = RunActivities(sessions, app.state.settings)
    runtime.plan(run_id)
    assert runtime.step(StepRequest(run_id, "start", [])).port == "main"
    assert (
        AgentActivities(sessions, app.state.settings)
        .step(StepRequest(run_id, "agent", ["start"]))
        .port
        == "main"
    )
    assert (
        ControlActivities(sessions, app.state.settings)
        .execute(StepRequest(run_id, "compose", ["agent"]))
        .port
        == "main"
    )
    detail = client.get(f"/api/v1/workspaces/{workspace}/runs/{run_id}").json()
    composed = next(item for item in detail["nodes"] if item["node_id"] == "compose")
    assert composed["data"] == {"record": {**email, "html": poster}}


@pytest.mark.skipif(
    not os.environ.get("FLOWCRAFT_TEST_TEMPORAL_ADDRESS"),
    reason="dedicated Temporal server required",
)
def test_agent_resumes_approved_tool_and_validates_final_output(client, app, sessions, monkeypatch):
    workspace, headers = create_account(client, "agent-tool-owner")
    enable_fixture(app, monkeypatch)
    settings = app.state.settings.model_copy(
        update={
            "temporal_workflow_queue": "agent-graph-" + uuid4().hex,
            "temporal_connector_queue": "agent-tools-" + uuid4().hex,
            "temporal_ai_queue": "agent-model-" + uuid4().hex,
        }
    )
    account = create_connected(sessions, settings, workspace, "google", "Fixture Gmail")
    payload = {"to": ["review@example.com"], "subject": "Weekly status", "body": "Ready."}
    run_id = queue_workflow(
        client,
        workspace,
        headers,
        [
            node("start", "manual_trigger"),
            node(
                "agent",
                "ai_agent",
                task="Send the approved report",
                input={"body": "Ready.", "token": "secret-fixture"},
                output_schema=OUTPUT,
                tools=[{"node_type": "gmail", "operation": "send_email", "connection_id": account}],
                max_steps=2,
            ),
        ],
        [edge("start", "agent")],
    )
    model_calls = []
    sends = []

    class Provider:
        def request(self, job, context, timeout):
            assert context["input"]["token"] == "[redacted]"
            model_calls.append(context)
            if context["observations"]:
                assert context["observations"] == [{"message_id": "fixture-message"}]
                return {"final": {"summary": "Approved email sent."}}
            return {
                "tool": {
                    "node_type": "gmail",
                    "operation": "send_email",
                    "connection_id": account,
                    "config": payload,
                }
            }

    def respond(request):
        sends.append(request.url.path)
        return httpx.Response(200, json={"id": "fixture-message"})

    monkeypatch.setattr("flowcraft.ai.reasoning.provider_for", lambda _: Provider())
    base = f"/api/v1/workspaces/{workspace}"

    async def verify():
        client_temporal = await Client.connect(
            os.environ["FLOWCRAFT_TEST_TEMPORAL_ADDRESS"], namespace=settings.temporal_namespace
        )
        run = RunActivities(sessions, settings)
        with ThreadPoolExecutor(max_workers=6) as executor:

            def ai_worker():
                return Worker(
                    client_temporal,
                    task_queue=settings.temporal_ai_queue,
                    activities=[AgentActivities(sessions, settings).step],
                    activity_executor=executor,
                    max_concurrent_activities=6,
                )

            graph = Worker(
                client_temporal,
                task_queue=settings.temporal_workflow_queue,
                workflows=[Interpreter],
                activities=[run.plan, run.step, run.skip, run.finish],
                activity_executor=executor,
                max_concurrent_activities=6,
            )
            connector = Worker(
                client_temporal,
                task_queue=settings.temporal_connector_queue,
                activities=[
                    ConnectorActivities(sessions, settings, httpx.MockTransport(respond)).execute
                ],
                activity_executor=executor,
                max_concurrent_activities=6,
            )
            async with graph, connector:
                async with ai_worker():
                    for event in claim(sessions):
                        await deliver(client_temporal, sessions, settings, event)
                    async with asyncio.timeout(60):
                        while not (pending := client.get(base + "/approvals").json()):
                            detail = client.get(base + "/runs/" + run_id).json()
                            assert detail["status"] in {"queued", "running"}, detail
                            await asyncio.sleep(0.25)
                assert not sends
                assert pending[0]["review"]["body"] == payload["body"]
                decision = client.post(
                    base + f"/approvals/{pending[0]['id']}/decision",
                    headers=headers,
                    json={"status": "approved"},
                )
                assert decision.status_code == 200, decision.text
                for event in claim(sessions):
                    await deliver(client_temporal, sessions, settings, event)
                async with ai_worker():
                    handle = client_temporal.get_workflow_handle("flowcraft:" + run_id)
                    await asyncio.wait_for(handle.result(), 60)

    asyncio.run(verify())
    finished = client.get(base + "/runs/" + run_id).json()
    assert finished["status"] == "succeeded", finished
    output = next(item["data"] for item in finished["nodes"] if item["node_id"] == "agent")
    assert output == {"summary": "Approved email sent."}
    assert sends == ["/gmail/v1/users/me/messages/send"]
    assert len(model_calls) == 2
