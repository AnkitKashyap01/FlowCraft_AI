import httpx
from test_connection_workflows import edge, node, queue_workflow
from test_workflow_drafts import create_account

from flowcraft.connectors.activities import ConnectorActivities
from flowcraft.orchestration.activities import RunActivities
from flowcraft.orchestration.wire import StepRequest


def test_saved_static_connection_runs_through_authorized_worker(client, app, sessions):
    workspace, headers = create_account(client, "slack-owner")
    base = f"/api/v1/workspaces/{workspace}"
    created = client.post(
        base + "/connections",
        headers=headers,
        json={
            "provider": "slack",
            "label": "Fixture Slack",
            "credentials": {"token": "fixture-token"},
        },
    )
    assert created.status_code == 201, created.text
    assert "fixture-token" not in created.text
    connection = created.json()["id"]
    run_id = queue_workflow(
        client,
        workspace,
        headers,
        [
            node("start", "manual_trigger"),
            node(
                "notify",
                "slack",
                "post_message",
                connection,
                channel_id="fixture",
                text="Status ready",
            ),
        ],
        [edge("start", "notify")],
    )

    def provider(request):
        assert request.headers["Authorization"] == "Bearer fixture-token"
        return httpx.Response(200, json={"ok": True, "ts": "1000.2"})

    start = RunActivities(sessions, app.state.settings)
    start.plan(run_id)
    start.step(StepRequest(run_id, "start", []))
    connector = ConnectorActivities(sessions, app.state.settings, httpx.MockTransport(provider))
    assert connector.execute(StepRequest(run_id, "notify", ["start"])).port == "main"
    run = client.get(base + "/runs/" + run_id).json()
    assert run["nodes"][-1]["data"] == {"message_id": "1000.2"}


def test_public_http_requires_the_workspaces_approved_host(client, app, sessions, monkeypatch):
    workspace, headers = create_account(client, "http-owner")
    base = f"/api/v1/workspaces/{workspace}"
    blocked = client.put(base + "/http-destinations", headers=headers, json={"host": "localhost"})
    assert blocked.status_code == 422
    approved = client.put(
        base + "/http-destinations", headers=headers, json={"host": "api.example.com"}
    )
    assert approved.status_code == 200
    run_id = queue_workflow(
        client,
        workspace,
        headers,
        [
            node("start", "manual_trigger"),
            node(
                "fetch",
                "http_request",
                "request",
                method="GET",
                url="https://api.example.com/status",
                auth="none",
            ),
        ],
        [edge("start", "fetch")],
    )
    monkeypatch.setattr(
        "flowcraft.connectors.destinations.send_pinned",
        lambda *_args: (200, {}, b'{"status":"ok"}'),
    )
    start = RunActivities(sessions, app.state.settings)
    assert start.plan(run_id).steps[-1].handler == "flowcraft.connector"
    start.step(StepRequest(run_id, "start", []))
    assert (
        ConnectorActivities(sessions, app.state.settings)
        .execute(StepRequest(run_id, "fetch", ["start"]))
        .port
        == "main"
    )
    run = client.get(base + "/runs/" + run_id).json()
    assert run["nodes"][-1]["data"] == {"status_code": 200, "body": {"status": "ok"}}
