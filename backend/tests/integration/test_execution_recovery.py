from sqlalchemy import select
from test_workflow_drafts import create_account

from flowcraft.orchestration.activities import RunActivities
from flowcraft.orchestration.models import ActionAttempt, NodeRun, Run, Trigger
from flowcraft.orchestration.wire import FinishRequest, StepRequest


def draft(client, base, headers, graph, name="Recovery test"):
    response = client.post(
        base + "/workflows", headers=headers, json={"name": name, "graph": graph}
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


def trigger_graph():
    return {"nodes": [{"id": "start", "type": "manual_trigger", "version": 1, "config": {}}]}


def recovery_graph():
    graph = trigger_graph()
    graph["nodes"] += [
        {"id": "completed", "type": "set_fields", "version": 1, "config": {"fields": {"id": 9}}},
        {"id": "broken", "type": "set_fields", "version": 1, "config": {"fields": {"done": True}}},
    ]
    graph["edges"] = [
        {"from": "start", "to": "completed", "port": "main"},
        {"from": "completed", "to": "broken", "port": "main"},
    ]
    return graph


def start(client, path, headers, **changes):
    response = client.post(
        path + "/runs", headers=headers, json={"expected_revision": 1, **changes}
    )
    assert response.status_code == 202, response.text
    return response.json()["id"]


def fail_after_completed(sessions, source_id):
    runtime = RunActivities(sessions)
    runtime.plan(source_id)
    runtime.step(StepRequest(source_id, "start", []))
    with sessions.begin() as db:
        db.add(
            NodeRun(
                run_id=source_id,
                node_id="completed",
                status="succeeded",
                port="main",
                data={"record": {"id": 9}},
                inspection={"parents": ["start"]},
            )
        )
        db.add(NodeRun(run_id=source_id, node_id="broken", status="failed", port="error"))
    runtime.finish(FinishRequest(source_id, "failed", "node_failed"))


def test_retry_preserves_completed_results_and_links_runs(client, sessions):
    workspace, headers = create_account(client, "retry")
    base = "/api/v1/workspaces/" + workspace
    graph = recovery_graph()
    workflow_id = draft(client, base, headers, graph)
    path = base + "/workflows/" + workflow_id
    source_id = start(client, path, headers, input={"order": 42})
    fail_after_completed(sessions, source_id)

    graph["nodes"][2]["config"]["fields"] = {"fixed": True}
    updated = client.patch(path, headers=headers, json={"expected_revision": 1, "graph": graph})
    assert updated.status_code == 200
    retry_path = base + "/runs/" + source_id + "/retry"
    reply = client.post(
        retry_path, headers=headers, json={"revision": "current", "expected_revision": 2}
    )
    assert reply.status_code == 202, reply.text
    run = reply.json()
    assert (run["revision"], run["retry_of_run_id"]) == (2, source_id)
    plan = RunActivities(sessions).plan(run["id"])
    assert set(plan.reused) == {"start", "completed"}
    detail = client.get(base + "/runs/" + run["id"]).json()
    assert {row["node_id"] for row in detail["nodes"]} == {"start", "completed"}
    assert (
        client.post(retry_path, headers=headers, json={"revision": "original"}).status_code == 409
    )


def test_retry_rejects_changed_completed_steps_and_uncertain_writes(client, sessions):
    workspace, headers = create_account(client, "uncertain-write")
    base = "/api/v1/workspaces/" + workspace
    graph = recovery_graph()
    workflow_id = draft(client, base, headers, graph)
    path = base + "/workflows/" + workflow_id
    source_id = start(client, path, headers)
    fail_after_completed(sessions, source_id)
    graph["nodes"][1]["config"]["fields"] = {"changed": True}
    assert (
        client.patch(
            path, headers=headers, json={"expected_revision": 1, "graph": graph}
        ).status_code
        == 200
    )
    retry_path = base + "/runs/" + source_id + "/retry"
    conflict = client.post(retry_path, headers=headers, json={"revision": "current"})
    assert conflict.status_code == 409
    assert conflict.json()["code"] == "retry_completed_steps_changed"
    with sessions.begin() as db:
        db.add(ActionAttempt(run_id=source_id, node_id="broken", status="started"))
    guarded = client.post(retry_path, headers=headers, json={"revision": "original"})
    assert guarded.status_code == 409
    assert guarded.json()["code"] == "retry_write_requires_review"


def test_replay_uses_original_input_until_data_is_discarded(client, sessions):
    workspace, headers = create_account(client, "historical")
    base = "/api/v1/workspaces/" + workspace
    workflow_id = draft(client, base, headers, trigger_graph())
    path = base + "/workflows/" + workflow_id
    source_id = start(client, path, headers, input={"amount": 42, "token": "private"})
    runtime = RunActivities(sessions)
    runtime.plan(source_id)
    runtime.step(StepRequest(source_id, "start", []))
    runtime.finish(FinishRequest(source_id, "succeeded"))
    assert client.get(base + "/runs/" + source_id).json()["replay_input"]["token"] == "[redacted]"
    replay_id = start(client, path, headers, replay_of_run_id=source_id)
    with sessions() as db:
        replay = db.get_one(Run, replay_id)
        assert replay.replay_of_run_id == source_id
        assert replay.input_data == {"amount": 42, "token": "private"}
    other_id = draft(client, base, headers, trigger_graph(), "Other workflow")
    assert (
        client.post(
            base + "/workflows/" + other_id + "/runs",
            headers=headers,
            json={"expected_revision": 1, "replay_of_run_id": source_id},
        ).status_code
        == 409
    )

    graph = {**trigger_graph(), "settings": {"execution_data": "none"}}
    assert (
        client.patch(
            path, headers=headers, json={"expected_revision": 1, "graph": graph}
        ).status_code
        == 200
    )
    discarded = start(client, path, headers, expected_revision=2, input={"amount": 77})
    runtime.plan(discarded)
    runtime.step(StepRequest(discarded, "start", []))
    runtime.finish(FinishRequest(discarded, "succeeded"))
    detail = client.get(base + "/runs/" + discarded).json()
    assert not detail["replay_available"] and detail["nodes"][0]["data"] is None
    with sessions() as db:
        assert db.get_one(Run, discarded).input_data is None


def test_disabled_step_passes_through_and_notes_are_not_steps(client, sessions):
    workspace, headers = create_account(client, "disabled")
    base = "/api/v1/workspaces/" + workspace
    graph = recovery_graph()
    graph["nodes"][1].update({"disabled": True, "config": {}})
    graph["notes"] = {"note": {"x": 12, "y": 38, "color": "mint", "text": "Check the order."}}
    workflow_id = draft(client, base, headers, graph)
    path = base + "/workflows/" + workflow_id
    run_id = start(client, path, headers, input={"order": 42})
    runtime = RunActivities(sessions)
    plan = runtime.plan(run_id)
    assert [step.node_id for step in plan.steps] == ["start", "completed", "broken"]
    assert plan.steps[1].handler == "flowcraft.step"
    runtime.step(StepRequest(run_id, "start", []))
    assert runtime.step(StepRequest(run_id, "completed", ["start"])).port == "main"
    detail = client.get(base + "/runs/" + run_id).json()
    assert detail["nodes"][1]["status"] == "disabled"
    assert detail["nodes"][1]["data"]["payload"] == {"order": 42}
    graph["nodes"][2]["config"]["fields"] = {"value": {"$ref": "completed.record"}}
    invalid = client.patch(path, headers=headers, json={"expected_revision": 1, "graph": graph})
    assert any(
        item["code"] == "disabled_step_reference"
        for item in invalid.json()["validation"]["requirements"]
    )


def test_published_failure_queues_error_workflow_and_passes_timeout_to_plan(client, sessions):
    workspace, headers = create_account(client, "error-handler")
    base = "/api/v1/workspaces/" + workspace
    handler = draft(client, base, headers, trigger_graph(), "Failure handler")
    assert (
        client.post(
            base + "/workflows/" + handler + "/publish",
            headers=headers,
            json={"expected_revision": 1},
        ).status_code
        == 200
    )
    graph = {**trigger_graph(), "settings": {"error_workflow_id": handler, "timeout_seconds": 2}}
    workflow_id = draft(client, base, headers, graph)
    path = base + "/workflows/" + workflow_id
    assert (
        client.post(path + "/publish", headers=headers, json={"expected_revision": 1}).status_code
        == 200
    )
    run_id = start(client, path, headers, mode="published")
    runtime = RunActivities(sessions)
    assert runtime.plan(run_id).timeout_seconds == 2
    runtime.finish(FinishRequest(run_id, "failed", "workflow_timed_out"))
    runtime.finish(FinishRequest(run_id, "failed", "workflow_timed_out"))
    with sessions() as db:
        notification = db.scalars(select(Run).where(Run.workflow_id == handler)).one()
        assert notification.mode == "error_handler"
        assert notification.input_data["run_id"] == run_id


def test_published_schedule_uses_the_workflow_timezone_override(client, sessions):
    workspace, headers = create_account(client, "timezone-override")
    base = "/api/v1/workspaces/" + workspace
    graph = {
        "nodes": [
            {
                "id": "start",
                "type": "schedule_trigger",
                "version": 1,
                "config": {"cron": "0 9 * * 1-5", "timezone": "UTC"},
            }
        ],
        "settings": {"timezone": "Asia/Kolkata"},
    }
    workflow_id = draft(client, base, headers, graph)
    path = base + "/workflows/" + workflow_id
    assert (
        client.post(path + "/publish", headers=headers, json={"expected_revision": 1}).status_code
        == 200
    )
    run_id = start(client, path, headers, mode="published")
    with sessions() as db:
        trigger = db.scalars(select(Trigger).where(Trigger.workflow_id == workflow_id)).one()
        assert trigger.config["timezone"] == "Asia/Kolkata"
        assert db.get_one(Run, run_id).input_data["timezone"] == "Asia/Kolkata"
