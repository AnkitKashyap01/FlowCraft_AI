import asyncio
import json
import os
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import timedelta
from uuid import uuid4

import httpx
import pytest
from temporalio.client import Client
from temporalio.worker import Worker
from test_connection_workflows import create_connected
from test_workflow_acceptance import EXAMPLES
from test_workflow_drafts import create_account

from flowcraft.ai.activities import AgentActivities
from flowcraft.ai.provider import DeterministicProvider
from flowcraft.connectors.activities import ConnectorActivities
from flowcraft.orchestration.activities import RunActivities
from flowcraft.orchestration.controls import ControlActivities
from flowcraft.orchestration.interpreter import Interpreter
from flowcraft.orchestration.models import Trigger, utcnow
from flowcraft.orchestration.relay import claim, deliver
from flowcraft.orchestration.store import dispatch_due_schedules


@pytest.mark.skipif(
    not os.environ.get("FLOWCRAFT_TEST_TEMPORAL_ADDRESS"),
    reason="dedicated Temporal server required",
)
def test_business_examples_execute_with_provider_fixtures(
    client, app, sessions, monkeypatch, tmp_path
):
    workspace, csrf = create_account(client, "business-examples")
    reviewer = client.get("/api/v1/auth/session").json()["user_id"]
    base = f"/api/v1/workspaces/{workspace}"
    monkeypatch.setenv("LLM_PROVIDER", "fixture")
    queue = "business-" + uuid4().hex
    settings = app.state.settings.model_copy(
        update={
            "llm_provider": "fixture",
            "artifact_directory": tmp_path / "artifacts",
            "temporal_workflow_queue": queue,
            "temporal_connector_queue": queue + "-connector",
            "temporal_ai_queue": queue + "-ai",
        }
    )
    connection = {
        "conn_google": create_connected(sessions, settings, workspace, "google", "Fixture Google"),
        "conn_microsoft": create_connected(
            sessions, settings, workspace, "microsoft", "Fixture Microsoft"
        ),
    }
    jira = client.post(
        base + "/connections",
        headers=csrf,
        json={
            "provider": "jira",
            "label": "Fixture Jira",
            "credentials": {
                "site": "test.atlassian.net",
                "email": "jira@example.com",
                "token": "test-fixture",
            },
        },
    )
    assert jira.status_code == 201
    connection["conn_jira"] = jira.json()["id"]
    run_ids = []
    for item in EXAMPLES:
        example = deepcopy(item)
        for node in example["graph"]["nodes"]:
            if node.get("connection_id"):
                node["connection_id"] = connection[node["connection_id"]]
            if node["type"] == "approval":
                node["config"]["reviewer_user_ids"] = [reviewer]
        draft = client.post(base + "/workflows", headers=csrf, json=example)
        assert draft.status_code == 201, draft.text
        assert draft.json()["validation"]["ready"], draft.text
        path = base + "/workflows/" + draft.json()["id"]
        published = client.post(path + "/publish", headers=csrf, json={"expected_revision": 1})
        assert published.status_code == 200, published.text
        if example["graph"]["nodes"][0]["type"] == "schedule_trigger":
            trigger_id = client.get(path + "/trigger").json()["id"]
            now = utcnow()
            with sessions.begin() as db:
                db.get_one(Trigger, trigger_id).next_at = now - timedelta(seconds=1)
            with sessions() as db:
                [run_id] = dispatch_due_schedules(db, now=now)
        else:
            response = client.post(
                path + "/runs",
                headers=csrf,
                json={
                    "mode": "published",
                    "expected_revision": 1,
                    "input": {"message_id": "fixture-mail"},
                },
            )
            assert response.status_code == 202, response.text
            run_id = response.json()["id"]
        run_ids.append(run_id)

    class FixtureModel(DeterministicProvider):
        def request(self, job, context, timeout):
            if job == "agent" and "priority" in context["output_schema"].get("properties", {}):
                return {"final": {"priority": "urgent"}}
            return super().request(job, context, timeout)

    monkeypatch.setattr("flowcraft.ai.reasoning.provider_for", lambda _: FixtureModel())
    monkeypatch.setattr(
        "flowcraft.orchestration.controls.code_transform",
        lambda _, config: {"details": json.dumps(config["input"]["branches"])},
    )
    observed = {}

    def respond(request):
        method, path = request.method, request.url.path
        body = json.loads(request.content) if request.content else {}
        if request.url.host == "sheets.googleapis.com":
            if method == "GET":
                return httpx.Response(200, json={"values": [["Revenue", 42]]})
            observed["log"] = body["values"]
            return httpx.Response(
                200, json={"updates": {"updatedRange": "Report Log!A1:B1", "updatedRows": 1}}
            )
        if path.endswith("/sendMail"):
            observed["email"] = body["message"]["body"]["content"]
            return httpx.Response(202)
        if request.url.host == "gmail.googleapis.com":
            return httpx.Response(200, json={"id": "fixture-mail", "snippet": "Urgent request"})
        if path == "/rest/api/3/issue":
            observed["issue"] = body["fields"]["summary"]
            return httpx.Response(201, json={"key": "SUP-17"})
        if path.endswith("/channels/channel_triage/messages"):
            observed["notification"] = body["body"]["content"]
            return httpx.Response(201, json={"id": "teams-message"})
        if path.endswith("/google_file"):
            if request.url.params.get("alt") == "media":
                return httpx.Response(
                    200, content=b"google file", headers={"Content-Type": "text/plain"}
                )
            return httpx.Response(200, json={"name": "Google.txt", "mimeType": "text/plain"})
        if path.endswith("/microsoft_file/content"):
            return httpx.Response(
                200, content=b"microsoft file", headers={"Content-Type": "text/plain"}
            )
        if path.endswith("/microsoft_file"):
            return httpx.Response(200, json={"name": "Microsoft.txt"})
        if path.endswith("/lists/list_archive/items"):
            observed["document"] = json.loads(body["fields"]["Details"])
            return httpx.Response(201, json={"id": "combined-item"})
        raise AssertionError((method, path))

    async def execute():
        temporal = await Client.connect(
            os.environ["FLOWCRAFT_TEST_TEMPORAL_ADDRESS"], namespace=settings.temporal_namespace
        )
        runtime = RunActivities(sessions, settings)
        controls = ControlActivities(sessions, settings)
        connector = ConnectorActivities(sessions, settings, httpx.MockTransport(respond))
        agent = AgentActivities(sessions, settings)
        with ThreadPoolExecutor(max_workers=14) as threads:
            workers = [
                Worker(
                    temporal,
                    task_queue=queue,
                    workflows=[Interpreter],
                    activity_executor=threads,
                    activities=[
                        runtime.plan,
                        runtime.step,
                        runtime.skip,
                        runtime.finish,
                        controls.execute,
                        controls.resume,
                    ],
                    max_concurrent_activities=6,
                ),
                Worker(
                    temporal,
                    task_queue=queue + "-connector",
                    activities=[connector.execute],
                    activity_executor=threads,
                    max_concurrent_activities=4,
                ),
                Worker(
                    temporal,
                    task_queue=queue + "-ai",
                    activities=[agent.step],
                    activity_executor=threads,
                    max_concurrent_activities=4,
                ),
            ]
            async with workers[0], workers[1], workers[2]:
                for event in claim(sessions):
                    await deliver(temporal, sessions, settings, event)
                async with asyncio.timeout(90):
                    while True:
                        pending = client.get(base + "/approvals").json()
                        if pending:
                            break
                        sale = client.get(base + "/runs/" + run_ids[0]).json()
                        assert sale["status"] in {"queued", "running"}, sale
                        await asyncio.sleep(0.2)
                    assert "email" not in observed
                    approved = client.post(
                        base + f"/approvals/{pending[0]['id']}/decision",
                        headers=csrf,
                        json={"status": "approved"},
                    )
                    assert approved.status_code == 200, approved.text
                    for event in claim(sessions):
                        await deliver(temporal, sessions, settings, event)
                    await asyncio.gather(
                        *(
                            temporal.get_workflow_handle("flowcraft:" + run_id).result()
                            for run_id in run_ids
                        )
                    )
                return pending[0]["review"]["body"]

    reviewed = asyncio.run(execute())
    for run_id in run_ids:
        result = client.get(base + "/runs/" + run_id).json()
        assert result["status"] == "succeeded", result
        events = client.get(base + "/runs/" + run_id + "/events").json()["items"]
        assert [event["sequence"] for event in events] == list(range(1, len(events) + 1))
    assert observed["email"] == reviewed
    assert observed["log"] == [["Sales report", True]]
    assert observed["issue"] == "Review urgent support message"
    assert observed["notification"] == "SUP-17"
    assert (
        observed["document"]["google"]["status"]
        == observed["document"]["microsoft"]["status"]
        == "succeeded"
    )
    assert len(list(settings.artifact_directory.iterdir())) == 2
