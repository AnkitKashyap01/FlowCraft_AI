import asyncio
import hmac
import json
import os
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from uuid import uuid4

import pytest
from sqlalchemy import select
from temporalio.client import Client
from temporalio.worker import Worker
from test_workflow_drafts import create_account

from flowcraft.core.config import Settings
from flowcraft.orchestration.activities import RunActivities
from flowcraft.orchestration.interpreter import Interpreter
from flowcraft.orchestration.models import OutboxEvent, Run, Trigger, utcnow
from flowcraft.orchestration.relay import claim, deliver
from flowcraft.orchestration.store import dispatch_due_schedules
from flowcraft.orchestration.wire import FinishRequest, StepRequest


def setup_workflow(client, workspace, headers, kind, config):
    base = f"/api/v1/workspaces/{workspace}"
    result = client.post(
        base + "/workflows",
        headers=headers,
        json={
            "name": kind,
            "graph": {"nodes": [{"id": "start", "type": kind, "version": 1, "config": config}]},
        },
    )
    assert result.status_code == 201, result.text
    path = base + "/workflows/" + result.json()["id"]
    published = client.post(path + "/publish", headers=headers, json={"expected_revision": 1})
    assert published.status_code == 200, published.text
    return path, published.json()


def hook_config(client, workspace, headers):
    secret = "test-webhook-signing-secret-only-with-32-bytes"
    response = client.post(
        f"/api/v1/workspaces/{workspace}/webhook-credentials",
        headers=headers,
        json={"label": "Test delivery", "secret": secret},
    )
    assert response.status_code == 201, response.text
    assert "secret" not in response.json()
    return {
        "signing_connection_id": response.json()["id"],
        "delivery_id_header": "X-Delivery-ID",
    }, secret


def post_delivery(client, path, secret, delivery_id="delivery-1", signature=None):
    body = json.dumps({"from": "signature-test", "token": "hide-me"}).encode()
    signature = signature or (
        "sha256="
        + hmac.new(
            secret.encode(),
            delivery_id.encode() + b"." + body,
            sha256,
        ).hexdigest()
    )
    return client.post(
        path + "?tag=first&tag=second",
        content=body,
        headers={"X-Delivery-ID": delivery_id, "X-Flowcraft-Signature": signature},
    )


def test_manual_snapshot_events_and_redaction(client, sessions):
    workspace, headers = create_account(client, "manual")
    path, version = setup_workflow(client, workspace, headers, "manual_trigger", {})
    start = client.post(
        path + "/runs",
        headers=headers,
        json={
            "mode": "draft",
            "expected_revision": 1,
            "input": {"example": 6, "api_key": "do-not-display"},
        },
    )
    assert start.status_code == 202, start.text
    run = start.json()
    assert run["version_id"] is None
    assert (
        client.patch(
            path, headers=headers, json={"expected_revision": 1, "name": "Changed draft"}
        ).status_code
        == 200
    )
    handlers = RunActivities(sessions)
    assert len(handlers.plan(run["id"]).steps) == 1
    assert handlers.step(StepRequest(run["id"], "start", [])).port == "main"
    assert handlers.step(StepRequest(run["id"], "start", [])).port == "main"
    handlers.finish(FinishRequest(run["id"], "succeeded"))
    base = f"/api/v1/workspaces/{workspace}/runs/{run['id']}"
    detail = client.get(base).json()
    assert detail["status"] == "succeeded"
    assert detail["revision"] == version["revision"] == 1
    assert detail["nodes"][0]["data"] == {
        "payload": {"example": 6, "api_key": "[redacted]"},
        "run_id": run["id"],
    }
    assert detail["nodes"][0]["input_data"] == {"example": 6, "api_key": "[redacted]"}
    assert detail["nodes"][0]["input_recorded"] is True
    first = client.get(base + "/events?limit=2").json()
    second = client.get(base + f"/events?after={first['next_cursor']}").json()
    assert [event["kind"] for event in first["items"] + second["items"]] == [
        "run_queued",
        "run_started",
        "node_started",
        "node_succeeded",
        "run_succeeded",
    ]
    with sessions() as db:
        assert (
            db.scalar(select(OutboxEvent).where(OutboxEvent.run_id == run["id"])).kind
            == "run_start"
        )


def test_step_target_and_pins_are_limited_to_draft_tests(client, sessions):
    workspace, headers = create_account(client, "step-test")
    base = f"/api/v1/workspaces/{workspace}"
    created = client.post(
        base + "/workflows",
        headers=headers,
        json={
            "name": "Test part of a workflow",
            "graph": {
                "nodes": [
                    {"id": "start", "type": "manual_trigger", "version": 1, "config": {}},
                    {
                        "id": "selected",
                        "type": "set_fields",
                        "version": 1,
                        "config": {"fields": {"ok": True}},
                    },
                    {
                        "id": "downstream",
                        "type": "set_fields",
                        "version": 1,
                        "config": {"fields": {"done": True}},
                    },
                ],
                "edges": [
                    {"from": "start", "to": "selected", "port": "main"},
                    {"from": "selected", "to": "downstream", "port": "main"},
                ],
                "pinned_data": {"start": {"payload": {"source": "pinned"}}},
            },
        },
    )
    assert created.status_code == 201, created.text
    path = base + "/workflows/" + created.json()["id"]
    version = client.post(path + "/publish", headers=headers, json={"expected_revision": 1})
    assert version.status_code == 200, version.text
    assert not version.json()["graph"].get("pinned_data")
    request = {"expected_revision": 1, "input": {"source": "live"}}
    rejected = client.post(
        path + "/runs",
        headers=headers,
        json={**request, "mode": "published", "target_node_id": "selected"},
    )
    assert rejected.status_code == 422
    handlers = RunActivities(sessions)
    for mode, target, expected_nodes, expected_source in [
        ("draft", "selected", ["start", "selected"], "pinned"),
        ("published", None, ["start", "selected", "downstream"], "live"),
    ]:
        started = client.post(
            path + "/runs",
            headers=headers,
            json={**request, "mode": mode, "target_node_id": target},
        )
        assert started.status_code == 202, started.text
        run_id = started.json()["id"]
        assert [step.node_id for step in handlers.plan(run_id).steps] == expected_nodes
        assert handlers.step(StepRequest(run_id, "start", [])).port == "main"
        detail = client.get(base + "/runs/" + run_id).json()
        assert detail["nodes"][0]["data"]["payload"]["source"] == expected_source


def test_schedule_occurrence_and_overlap(client, sessions):
    workspace, headers = create_account(client, "schedule")
    path, version = setup_workflow(
        client,
        workspace,
        headers,
        "schedule_trigger",
        {"cron": "* * * * *", "timezone": "Asia/Kolkata"},
    )
    trigger_view = client.get(path + "/trigger").json()
    assert trigger_view["version_id"] == version["id"]
    occurrence = datetime(2030, 1, 1, 9, tzinfo=UTC)
    with sessions.begin() as db:
        db.get_one(Trigger, trigger_view["id"]).next_at = occurrence
    with sessions() as db:
        [first] = dispatch_due_schedules(db, now=occurrence)
        assert dispatch_due_schedules(db, now=occurrence) == []
        [second] = dispatch_due_schedules(db, now=occurrence + timedelta(minutes=1))
        assert db.get_one(Run, first).status == "queued"
        assert db.get_one(Run, second).status == "skipped"
    handlers = RunActivities(sessions)
    handlers.plan(first)
    handlers.step(StepRequest(first, "start", []))
    handlers.finish(FinishRequest(first, "succeeded"))
    run_view = client.get(f"/api/v1/workspaces/{workspace}/runs/{first}").json()
    assert run_view["nodes"][0]["data"] == {
        "scheduled_at": occurrence.isoformat(),
        "timezone": "Asia/Kolkata",
    }
    assert (
        client.put(path + "/trigger", headers=headers, json={"enabled": False}).json()["enabled"]
        is False
    )


def test_webhook_signature_scope_and_deduplication(client, sessions):
    workspace, headers = create_account(client, "webhook")
    config, secret = hook_config(client, workspace, headers)
    path, version = setup_workflow(client, workspace, headers, "webhook_trigger", config)
    hook = "/api/v1/hooks/" + client.get(path + "/trigger").json()["id"]
    assert post_delivery(client, hook, secret, signature="sha256=invalid").status_code == 401
    first = post_delivery(client, hook, secret)
    second = post_delivery(client, hook, secret)
    assert first.status_code == second.status_code == 202
    assert first.json()["deduplicated"] is False
    assert second.json() == {"run_id": first.json()["run_id"], "deduplicated": True}
    run_id = first.json()["run_id"]
    handlers = RunActivities(sessions)
    handlers.plan(run_id)
    handlers.step(StepRequest(run_id, "start", []))
    handlers.finish(FinishRequest(run_id, "succeeded"))
    result = client.get(f"/api/v1/workspaces/{workspace}/runs/{run_id}").json()
    assert result["version_id"] == version["id"]
    assert result["nodes"][0]["data"] == {
        "body": {"from": "signature-test", "token": "[redacted]"},
        "delivery_id": "delivery-1",
        "query": {"tag": ["first", "second"]},
    }
    workspace2, headers2 = create_account(client, "outside-webhook")
    denied = client.post(
        f"/api/v1/workspaces/{workspace2}/workflows",
        headers=headers2,
        json={
            "name": "Outside",
            "graph": {
                "nodes": [
                    {"id": "start", "type": "webhook_trigger", "version": 1, "config": config}
                ]
            },
        },
    )
    assert (
        denied.json()["validation"]["requirements"][0]["code"] == "signing_connection_unavailable"
    )
    assert client.get(f"/api/v1/workspaces/{workspace}/runs/{run_id}").status_code == 404


def test_cancel_queued_run_is_idempotent(client, sessions):
    workspace, headers = create_account(client, "cancel-run")
    path, _ = setup_workflow(client, workspace, headers, "manual_trigger", {})
    run = client.post(path + "/runs", headers=headers, json={"expected_revision": 1}).json()
    run_url = f"/api/v1/workspaces/{workspace}/runs/{run['id']}"
    for _ in range(2):
        result = client.post(run_url + "/cancel", headers=headers)
        assert result.status_code == 202
        assert result.json()["status"] == "canceled"
    assert not RunActivities(sessions).plan(run["id"]).steps
    events = client.get(run_url + "/events").json()["items"]
    assert [event["kind"] for event in events] == [
        "run_queued",
        "run_cancel_requested",
        "run_canceled",
    ]


@pytest.mark.skipif(
    not os.environ.get("FLOWCRAFT_TEST_TEMPORAL_ADDRESS"),
    reason="dedicated Temporal server required",
)
def test_real_temporal_dispatch_replay_and_worker_restart(client, sessions):
    workspace, headers = create_account(client, "temporal")
    path, version = setup_workflow(client, workspace, headers, "manual_trigger", {})

    def start(value):
        result = client.post(
            path + "/runs",
            headers=headers,
            json={
                "mode": "published",
                "expected_revision": version["revision"],
                "input": {"iteration": value},
            },
        )
        assert result.status_code == 202, result.text
        return result.json()["id"]

    config, secret = hook_config(client, workspace, headers)
    hook_path, _ = setup_workflow(client, workspace, headers, "webhook_trigger", config)
    hook_id = client.get(hook_path + "/trigger").json()["id"]
    webhook_run = post_delivery(client, "/api/v1/hooks/" + hook_id, secret).json()["run_id"]
    schedule_path, _ = setup_workflow(
        client,
        workspace,
        headers,
        "schedule_trigger",
        {"cron": "* * * * *", "timezone": "UTC"},
    )
    schedule_id = client.get(schedule_path + "/trigger").json()["id"]
    occurrence = datetime(2031, 1, 1, 10, tzinfo=UTC)
    with sessions.begin() as db:
        db.get_one(Trigger, schedule_id).next_at = occurrence
    with sessions() as db:
        [scheduled_run] = dispatch_due_schedules(db, now=occurrence)

    address = os.environ["FLOWCRAFT_TEST_TEMPORAL_ADDRESS"]
    settings = Settings(
        temporal_address=address, temporal_workflow_queue="flowcraft-tests-" + uuid4().hex
    )
    handlers = RunActivities(sessions)

    async def verify():
        temporal = await Client.connect(address, namespace=settings.temporal_namespace)
        with ThreadPoolExecutor(max_workers=4) as executor:

            def worker():
                return Worker(
                    temporal,
                    task_queue=settings.temporal_workflow_queue,
                    workflows=[Interpreter],
                    activities=[handlers.plan, handlers.step, handlers.skip, handlers.finish],
                    activity_executor=executor,
                    max_concurrent_activities=4,
                )

            async def drain():
                events = claim(sessions)
                for event in events:
                    await deliver(temporal, sessions, settings, event)

            first_id = start(1)
            async with worker():
                await drain()
                await asyncio.wait_for(
                    temporal.get_workflow_handle("flowcraft:" + first_id).result(), 60
                )

                for trigger_run in (webhook_run, scheduled_run):
                    await asyncio.wait_for(
                        temporal.get_workflow_handle("flowcraft:" + trigger_run).result(),
                        25,
                    )

            second_id = start(2)
            await drain()
            with sessions.begin() as db:
                event = db.scalar(select(OutboxEvent).where(OutboxEvent.run_id == second_id))
                event.delivered_at = None
                event.available_at = utcnow()
            await drain()

            async with worker():
                await asyncio.wait_for(
                    temporal.get_workflow_handle("flowcraft:" + second_id).result(), 60
                )
            return first_id, second_id

    ids = asyncio.run(verify())
    for trigger_run, field in ((webhook_run, "delivery_id"), (scheduled_run, "scheduled_at")):
        result = client.get(f"/api/v1/workspaces/{workspace}/runs/{trigger_run}").json()
        assert result["status"] == "succeeded"
        assert field in result["nodes"][0]["data"]
    for index, run_id in enumerate(ids, 1):
        path = f"/api/v1/workspaces/{workspace}/runs/{run_id}"
        result = client.get(path).json()
        assert result["status"] == "succeeded"
        assert result["nodes"][0]["data"]["payload"] == {"iteration": index}
        assert [
            event["sequence"] for event in client.get(path + "/events").json()["items"]
        ] == list(range(1, 6))
