import asyncio
import os
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from temporalio.client import Client
from temporalio.worker import Worker
from test_connection_workflows import node, queue_workflow
from test_workflow_drafts import create_account

from flowcraft.api.errors import ApiError
from flowcraft.approvals.models import Approval
from flowcraft.approvals.service import guard_write
from flowcraft.orchestration.activities import RunActivities
from flowcraft.orchestration.controls import ControlActivities
from flowcraft.orchestration.interpreter import Interpreter
from flowcraft.orchestration.models import Run, utcnow
from flowcraft.orchestration.relay import claim, deliver
from flowcraft.orchestration.wire import StepRequest


def edge(source, target, port="main"):
    return {"from": source, "to": target, "port": port}


def get_run(client, workspace, run_id):
    return client.get(f"/api/v1/workspaces/{workspace}/runs/{run_id}").json()


def test_if_filter_and_set_fields(client, app, sessions):
    workspace, headers = create_account(client, "data-nodes")
    run_id = queue_workflow(
        client,
        workspace,
        headers,
        [
            node("start", "manual_trigger"),
            node("choose", "if", condition={"op": "exists", "left": {"$ref": "input.missing"}}),
            node(
                "select",
                "filter",
                items=[{"amount": 0}, {"amount": 5}],
                condition={
                    "op": "gt",
                    "left": {"$ref": "input.amount"},
                    "right": 0,
                },
            ),
            node("stamp", "set_fields", mode="merge", fields={"processed": True}),
        ],
        [edge("start", "choose"), edge("choose", "select", "false"), edge("select", "stamp")],
    )
    runtime = RunActivities(sessions, app.state.settings)
    controls = ControlActivities(sessions, app.state.settings)
    runtime.plan(run_id)
    assert runtime.step(StepRequest(run_id, "start", [])).port == "main"
    assert controls.execute(StepRequest(run_id, "choose", ["start"])).port == "false"
    assert controls.execute(StepRequest(run_id, "select", ["choose"])).port == "main"
    assert controls.execute(StepRequest(run_id, "stamp", ["select"])).port == "main"
    nodes = {result["node_id"]: result for result in get_run(client, workspace, run_id)["nodes"]}
    assert nodes["stamp"]["data"]["record"] == {
        "items": [{"amount": 5}],
        "matched_count": 1,
        "processed": True,
    }


def test_review_assignment_and_exact_write_guard(app, sessions):
    with TestClient(app) as owner, TestClient(app) as outsider:
        workspace, headers = create_account(owner, "review-owner")
        _, outsider_headers = create_account(outsider, "outside-review")
        reviewer = owner.get("/api/v1/auth/session").json()["user_id"]
        run_id = queue_workflow(
            owner,
            workspace,
            headers,
            [
                node("start", "manual_trigger"),
                node(
                    "approval",
                    "approval",
                    title="Review exact email",
                    reviewer_user_ids=[reviewer],
                    review={"body": "Reviewed"},
                ),
                node("after", "set_fields", fields={"body": {"$ref": "approval.review.body"}}),
            ],
            [edge("start", "approval"), edge("approval", "after", "approved")],
        )
        runtime = RunActivities(sessions, app.state.settings)
        controls = ControlActivities(sessions, app.state.settings)
        runtime.plan(run_id)
        runtime.step(StepRequest(run_id, "start", []))
        proposal = controls.execute(StepRequest(run_id, "approval", ["start"]))
        endpoint = f"/api/v1/workspaces/{workspace}/approvals/{proposal.approval_id}"
        assert owner.get(endpoint).json()["review"] == {"body": "Reviewed"}
        denied = outsider.post(
            endpoint + "/decision", headers=outsider_headers, json={"status": "approved"}
        )
        assert denied.status_code == 404
        assert (
            owner.post(
                endpoint + "/decision", headers=headers, json={"status": "approved"}
            ).status_code
            == 200
        )
        assert (
            owner.post(
                endpoint + "/decision", headers=headers, json={"status": "approved"}
            ).status_code
            == 200
        )
        assert (
            owner.post(
                endpoint + "/decision", headers=headers, json={"status": "rejected"}
            ).status_code
            == 409
        )
        assert controls.resume(StepRequest(run_id, "approval", ["start"])).port == "approved"
        with sessions() as db:
            run = db.get_one(Run, run_id)
            guard_write(db, run, "after", {"body": "Reviewed"})
            with pytest.raises(ApiError) as changed:
                guard_write(db, run, "after", {"body": "Changed"})
            assert changed.value.code == "approval_payload_changed"


@pytest.mark.skipif(
    not os.environ.get("FLOWCRAFT_TEST_TEMPORAL_ADDRESS"),
    reason="dedicated Temporal server required",
)
def test_split_join_loop_subworkflow_wait_and_approval_resume_after_restart(client, app, sessions):
    workspace, headers = create_account(client, "recovery-controls")
    reviewer = client.get("/api/v1/auth/session").json()["user_id"]
    base = f"/api/v1/workspaces/{workspace}"
    template = client.post(
        base + "/workflows",
        headers=headers,
        json={
            "name": "Reusable body",
            "graph": {
                "nodes": [
                    node("start", "manual_trigger"),
                    node(
                        "map",
                        "set_fields",
                        mode="replace",
                        fields={
                            "item": {"$ref": "input.item"},
                            "index": {"$ref": "input.index"},
                        },
                    ),
                ],
                "edges": [edge("start", "map")],
            },
        },
    )
    assert template.status_code == 201, template.text
    published = client.post(
        base + "/workflows/" + template.json()["id"] + "/publish",
        headers=headers,
        json={"expected_revision": 1},
    )
    assert published.status_code == 200, published.text
    version = published.json()["id"]
    run_id = queue_workflow(
        client,
        workspace,
        headers,
        [
            node("start", "manual_trigger"),
            node("split", "parallel_split", branches=["a", "b"], join_node_id="join"),
            node("left", "set_fields", mode="replace", fields={"region": "a"}),
            node("right", "set_fields", mode="replace", fields={"region": "b"}),
            node("join", "join", split_node_id="split", failure_policy="collect"),
            node(
                "loop",
                "for_each",
                items=["one", "two", "three"],
                body_workflow_version_id=version,
                concurrency=2,
            ),
            node(
                "child",
                "subworkflow",
                workflow_version_id=version,
                input={"item": "separate", "index": 10},
            ),
            node("wait", "wait", mode="duration", seconds=1),
            node(
                "review",
                "approval",
                reviewer_user_ids=[reviewer],
                title="Approve the report",
                review={"message": "Ready"},
                expires_in_seconds=120,
            ),
            node(
                "done",
                "set_fields",
                mode="replace",
                fields={"approved": {"$ref": "review.review.message"}},
            ),
        ],
        [
            edge("start", "split"),
            edge("split", "left", "a"),
            edge("split", "right", "b"),
            edge("left", "join"),
            edge("right", "join"),
            edge("join", "loop"),
            edge("loop", "child"),
            edge("child", "wait"),
            edge("wait", "review"),
            edge("review", "done", "approved"),
        ],
    )
    settings = app.state.settings.model_copy(
        update={"temporal_workflow_queue": "test-control-" + uuid4().hex}
    )

    async def verify():
        temporal = await Client.connect(
            os.environ["FLOWCRAFT_TEST_TEMPORAL_ADDRESS"], namespace=settings.temporal_namespace
        )
        runtime = RunActivities(sessions, settings)
        control = ControlActivities(sessions, settings)

        async def drain():
            for event in claim(sessions):
                await deliver(temporal, sessions, settings, event)

        with ThreadPoolExecutor(max_workers=8) as threads:

            def start_worker():
                return Worker(
                    temporal,
                    task_queue=settings.temporal_workflow_queue,
                    workflows=[Interpreter],
                    activities=[
                        runtime.plan,
                        runtime.step,
                        runtime.skip,
                        runtime.finish,
                        control.execute,
                        control.resume,
                    ],
                    activity_executor=threads,
                    max_concurrent_activities=8,
                )

            approval_id = ""
            async with start_worker():
                await drain()
                async with asyncio.timeout(30):
                    while not approval_id:
                        pending = client.get(base + "/approvals").json()
                        if pending:
                            approval_id = pending[0]["id"]
                            break
                        detail = get_run(client, workspace, run_id)
                        assert detail["status"] in {"queued", "running"}, detail
                        await asyncio.sleep(0.25)

            decision = client.post(
                base + f"/approvals/{approval_id}/decision",
                headers=headers,
                json={
                    "status": "approved",
                    "note": "Verified",
                },
            )
            assert decision.status_code == 200, decision.text
            await drain()
            async with start_worker():
                handle = temporal.get_workflow_handle("flowcraft:" + run_id)
                await asyncio.wait_for(handle.result(), 20)

    asyncio.run(verify())
    detail = get_run(client, workspace, run_id)
    assert detail["status"] == "succeeded", detail
    nodes = {item["node_id"]: item["data"] for item in detail["nodes"]}
    assert nodes["join"]["branches"]["a"]["data"]["record"] == {"region": "a"}
    assert nodes["join"]["branches"]["b"]["data"]["record"] == {"region": "b"}
    assert [row["record"]["item"] for row in nodes["loop"]["results"]] == ["one", "two", "three"]
    assert nodes["child"]["result"]["record"]["index"] == 10
    assert nodes["wait"]["resumed_at"]
    assert nodes["review"]["note"] == "Verified"
    assert nodes["done"]["record"] == {"approved": "Ready"}


def test_expired_approval_routes_and_blocks_write(client, app, sessions):
    workspace, headers = create_account(client, "expired-review")
    reviewer = client.get("/api/v1/auth/session").json()["user_id"]
    run_id = queue_workflow(
        client,
        workspace,
        headers,
        [
            node("start", "manual_trigger"),
            node(
                "review",
                "approval",
                reviewer_user_ids=[reviewer],
                title="Review",
                review={"text": "Draft"},
            ),
            node("after", "set_fields", fields={"closed": True}),
        ],
        [edge("start", "review"), edge("review", "after", "expired")],
    )
    runtime = RunActivities(sessions, app.state.settings)
    control = ControlActivities(sessions, app.state.settings)
    runtime.plan(run_id)
    runtime.step(StepRequest(run_id, "start", []))
    request = StepRequest(run_id, "review", ["start"])
    result = control.execute(request)
    with sessions.begin() as db:
        db.get_one(Approval, result.approval_id).expires_at = utcnow() - timedelta(seconds=1)
    assert control.resume(request).port == "expired"
    with sessions() as db, pytest.raises(ApiError) as error:
        guard_write(db, db.get_one(Run, run_id), "after", {"text": "Draft"})
    assert error.value.code == "approval_required"
