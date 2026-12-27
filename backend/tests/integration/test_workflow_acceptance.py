import asyncio
import json
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from time import monotonic, sleep
from uuid import uuid4

import pytest
from temporalio.client import Client
from temporalio.worker import Worker
from test_workflow_drafts import create_account

from flowcraft.ai.activities import AgentActivities
from flowcraft.connectors.activities import ConnectorActivities
from flowcraft.connectors.destinations import HttpDestination
from flowcraft.orchestration.activities import RunActivities
from flowcraft.orchestration.controls import ControlActivities
from flowcraft.orchestration.interpreter import Interpreter
from flowcraft.orchestration.models import Run
from flowcraft.orchestration.relay import claim, deliver
from flowcraft.orchestration.store import enqueue_run, utc_timestamp
from flowcraft.workflows.catalog import OPERATIONS
from flowcraft.workflows.models import Workflow
from flowcraft.workflows.schemas import Graph
from flowcraft.workflows.validation import validate_graph
from flowcraft.workspaces.accounts import create_owner

EXAMPLES = json.loads(
    (Path(__file__).resolve().parents[3] / "docs/examples/workflows.json").read_text("utf-8")
)


@pytest.mark.parametrize("example", EXAMPLES, ids=lambda example: example["name"])
def test_business_example_workflow_contract(example):
    graph = Graph.model_validate(example["graph"])
    report = validate_graph(graph, lambda *_: [])
    assert report.ready, report.model_dump_json()
    for node in graph.nodes:
        operation = OPERATIONS[(node.type, node.version, node.operation)]
        operation.mapped_config.model_validate(node.config)


@pytest.mark.skipif(
    not os.environ.get("FLOWCRAFT_TEST_TEMPORAL_ADDRESS"),
    reason="dedicated Temporal server required",
)
def test_30_runs_across_three_workspaces(app, sessions, monkeypatch):
    queue = "load-" + uuid4().hex
    settings = app.state.settings.model_copy(
        update={
            "llm_provider": "fixture",
            "temporal_workflow_queue": queue,
            "temporal_connector_queue": queue + "-connector",
            "temporal_ai_queue": queue + "-ai",
        }
    )
    summaries = []
    modes = [
        ("set_fields", None, {"fields": {"status": "complete"}, "mode": "replace"}),
        (
            "http_request",
            "request",
            {"method": "GET", "url": "https://api.example.com/status", "auth": "none"},
        ),
        (
            "ai_agent",
            None,
            {
                "task": "Summarize the report.",
                "input": {"summary": "Fixture report"},
                "output_schema": {
                    "type": "object",
                    "properties": {"summary": {"type": "string"}},
                    "required": ["summary"],
                },
            },
        ),
    ]
    for index, (kind, operation, config) in enumerate(modes):
        with sessions() as db:
            user, workspace = create_owner(
                db,
                name="Load owner",
                email=f"load-owner-{index}@example.com",
                password="load-fixture-password",
                workspace_name=f"Load workspace {index + 1}",
            )
            if kind == "http_request":
                db.add(HttpDestination(workspace_id=workspace.id, host="api.example.com"))
            graph = {
                "schema_version": 1,
                "nodes": [
                    {"id": "start", "type": "manual_trigger", "version": 1, "config": {}},
                    {
                        "id": "work",
                        "type": kind,
                        "version": 1,
                        "operation": operation,
                        "config": config,
                    },
                ],
                "edges": [{"from": "start", "port": "main", "to": "work"}],
                "layout": {},
            }
            workflow = Workflow(workspace_id=workspace.id, name=f"Load {kind}", graph=graph)
            db.add(workflow)
            db.flush()
            for count in range(10):
                run = enqueue_run(
                    db,
                    workflow,
                    user.id,
                    mode="draft",
                    graph=graph,
                    revision=1,
                    input_data={"item": count},
                )
                summaries.append((workspace.id, run.id))
            db.commit()

    def slow_connector(*args):
        sleep(0.2)
        return 200, {"Content-Type": "application/json"}, b'{"status":"ready"}'

    monkeypatch.setattr("flowcraft.connectors.destinations.send_pinned", slow_connector)

    async def run_all():
        started = monotonic()
        temporal = await Client.connect(
            os.environ["FLOWCRAFT_TEST_TEMPORAL_ADDRESS"], namespace=settings.temporal_namespace
        )
        runtime = RunActivities(sessions, settings)
        controls = ControlActivities(sessions, settings)
        connector = ConnectorActivities(sessions, settings)
        agent = AgentActivities(sessions, settings)
        with ThreadPoolExecutor(max_workers=18) as threads:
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
                    max_concurrent_activities=8,
                ),
                Worker(
                    temporal,
                    task_queue=queue + "-connector",
                    activities=[connector.execute],
                    activity_executor=threads,
                    max_concurrent_activities=5,
                ),
                Worker(
                    temporal,
                    task_queue=queue + "-ai",
                    activities=[agent.step],
                    activity_executor=threads,
                    max_concurrent_activities=5,
                ),
            ]
            async with workers[0], workers[1], workers[2]:
                async with asyncio.timeout(120):
                    while events := claim(sessions):
                        await asyncio.gather(
                            *(deliver(temporal, sessions, settings, event) for event in events)
                        )
                    await asyncio.gather(
                        *(
                            temporal.get_workflow_handle("flowcraft:" + run_id).result()
                            for _, run_id in summaries
                        )
                    )
        return monotonic() - started

    elapsed = asyncio.run(run_all())
    with sessions() as db:
        rows = [db.get_one(Run, run_id) for _, run_id in summaries]
        assert {row.workspace_id for row in rows} == {workspace for workspace, _ in summaries}
        assert all(row.status == "succeeded" for row in rows), [
            (row.id, row.status, row.error) for row in rows if row.status != "succeeded"
        ]
        delays = sorted(
            (utc_timestamp(run.started_at) - utc_timestamp(run.created_at)).total_seconds()
            for run in rows
        )
    print(
        f"Load verification: {len(rows)} runs / 3 workspaces in {elapsed:.2f}s, "
        f"throughput {len(rows) / elapsed:.2f} runs/s, queue p95 {delays[28]:.2f}s",
    )


@pytest.mark.skipif(
    not os.environ.get("FLOWCRAFT_TEST_TEMPORAL_ADDRESS"),
    reason="dedicated Temporal server required",
)
def test_wait_recovery_preserves_published_snapshot(client, app, sessions):
    workspace, headers = create_account(client, "pinned-wait")
    base = f"/api/v1/workspaces/{workspace}"
    graph = {
        "nodes": [
            {"id": "start", "type": "manual_trigger", "version": 1, "config": {}},
            {
                "id": "timer",
                "type": "wait",
                "version": 1,
                "config": {"mode": "duration", "seconds": 4},
            },
            {
                "id": "result",
                "type": "set_fields",
                "version": 1,
                "config": {"mode": "replace", "fields": {"result": "old"}},
            },
        ],
        "edges": [
            {"from": "start", "port": "main", "to": "timer"},
            {"from": "timer", "port": "main", "to": "result"},
        ],
    }
    draft = client.post(
        base + "/workflows", headers=headers, json={"name": "Pinned timer", "graph": graph}
    ).json()
    path = base + "/workflows/" + draft["id"]
    version = client.post(path + "/publish", headers=headers, json={"expected_revision": 1}).json()
    result = client.post(
        path + "/runs", headers=headers, json={"mode": "published", "expected_revision": 1}
    )
    assert result.status_code == 202
    run_id = result.json()["id"]
    settings = app.state.settings.model_copy(
        update={"temporal_workflow_queue": "timer-test-" + uuid4().hex}
    )

    async def recover():
        temporal = await Client.connect(
            os.environ["FLOWCRAFT_TEST_TEMPORAL_ADDRESS"], namespace=settings.temporal_namespace
        )
        runtime = RunActivities(sessions, settings)
        controls = ControlActivities(sessions, settings)
        with ThreadPoolExecutor(max_workers=6) as threads:

            def worker():
                return Worker(
                    temporal,
                    task_queue=settings.temporal_workflow_queue,
                    workflows=[Interpreter],
                    activities=[
                        runtime.plan,
                        runtime.step,
                        runtime.skip,
                        runtime.finish,
                        controls.execute,
                        controls.resume,
                    ],
                    activity_executor=threads,
                    max_concurrent_activities=6,
                )

            async with worker():
                for event in claim(sessions):
                    await deliver(temporal, sessions, settings, event)
                async with asyncio.timeout(60):
                    while True:
                        detail = client.get(base + "/runs/" + run_id).json()
                        if any(
                            item["node_id"] == "timer" and item["status"] == "waiting"
                            for item in detail["nodes"]
                        ):
                            break
                        assert detail["status"] == "running" or detail["status"] == "queued", detail
                        await asyncio.sleep(0.1)
            graph["nodes"][-1]["config"]["fields"]["result"] = "new"
            updated = client.patch(
                path, headers=headers, json={"expected_revision": 1, "graph": graph}
            )
            assert updated.status_code == 200
            newer = client.post(
                path + "/publish", headers=headers, json={"expected_revision": 2}
            ).json()
            assert newer["id"] != version["id"]
            async with worker():
                handle = temporal.get_workflow_handle("flowcraft:" + run_id)
                await asyncio.wait_for(handle.result(), 60)

    asyncio.run(recover())
    detail = client.get(base + "/runs/" + run_id).json()
    assert detail["version_id"] == version["id"]
    assert detail["nodes"][-1]["data"] == {"record": {"result": "old"}}
