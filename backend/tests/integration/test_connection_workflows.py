import asyncio
import json
import os
from concurrent.futures import ThreadPoolExecutor
from time import time
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from temporalio.client import Client
from temporalio.worker import Worker
from test_workflow_drafts import create_account

from flowcraft.connectors.activities import ConnectorActivities
from flowcraft.connectors.models import Connection
from flowcraft.connectors.oauth import GOOGLE_SCOPES, MS_SCOPES
from flowcraft.connectors.secrets import decrypt_secret, encrypt_secret
from flowcraft.db.models import User
from flowcraft.orchestration.activities import RunActivities
from flowcraft.orchestration.interpreter import Interpreter
from flowcraft.orchestration.models import ActionAttempt, Run
from flowcraft.orchestration.relay import claim, deliver
from flowcraft.orchestration.wire import StepRequest


def create_connected(sessions, settings, workspace, provider, label):
    from sqlalchemy import select

    scopes = list((GOOGLE_SCOPES if provider == "google" else MS_SCOPES).values())
    with sessions.begin() as db:
        owner = db.scalar(select(User.id))
        token = {
            "access_token": "fixture-access",
            "refresh_token": "fixture-refresh",
            "expires_at": time() + 3600,
            "scopes": scopes,
        }
        connection = Connection(
            workspace_id=workspace,
            created_by=owner,
            kind=provider,
            label=label,
            scopes=scopes,
            encrypted_secret=encrypt_secret(settings, token),
            status="ready",
        )
        db.add(connection)
        db.flush()
        return connection.id


def test_oauth_state_is_bound_to_session_and_single_use(app, sessions, monkeypatch):
    app.state.settings = app.state.settings.model_copy(
        update={
            "google_oauth_client_id": "fixture-client",
            "google_oauth_client_secret": SecretStr("fixture-secret"),
        }
    )
    calls = []

    def exchange(config, code, verifier):
        assert config.redirect_uri.endswith("/connections/oauth/google/callback")
        assert code == "fixture-code"
        assert len(verifier) >= 43
        calls.append(code)
        return {
            "access_token": "fixture-access",
            "refresh_token": "fixture-refresh",
            "expires_at": time() + 3600,
            "scopes": config.scopes,
        }

    class Adapter:
        def test_connection(self):
            return "demo@example.com"

    monkeypatch.setattr("flowcraft.api.connections.exchange_code", exchange)
    monkeypatch.setattr("flowcraft.api.connections.adapter_for", lambda *_: Adapter())
    with TestClient(app) as first, TestClient(app) as second:
        workspace, headers = create_account(first, "oauth-owner")
        create_account(second, "oauth-other")
        path = f"/api/v1/workspaces/{workspace}/connections"
        result = first.post(
            path, headers=headers, json={"provider": "google", "label": "Demo Google"}
        )
        assert result.json()["status"] == "needs_setup"
        connection_id = result.json()["id"]
        auth = first.post(
            path + f"/{connection_id}/oauth/start", headers=headers, json={"read_only": True}
        )
        assert auth.status_code == 200, auth.text
        params = parse_qs(urlsplit(auth.json()["authorization_url"]).query)
        assert params["code_challenge_method"] == ["S256"]
        assert "spreadsheets" not in params["scope"][0].split()
        assert GOOGLE_SCOPES["sheets_write"] not in params["scope"][0].split()
        callback = "/api/v1/connections/oauth/google/callback"
        callback_params = {"state": params["state"][0], "code": "fixture-code"}
        assert second.get(callback, params=callback_params).json()["code"] == "invalid_oauth_state"
        completed = first.get(callback, params=callback_params, follow_redirects=False)
        assert completed.status_code == 303
        assert completed.headers["location"].endswith("&connection=ready")
        assert first.get(callback, params=callback_params).json()["code"] == "invalid_oauth_state"
        assert calls == ["fixture-code"]
        result = first.get(path)
        assert result.json()[0]["account_label"] == "demo@example.com"
        assert "fixture-access" not in result.text
        with sessions() as db:
            connection = db.get_one(Connection, connection_id)
            assert "fixture-access" not in connection.encrypted_secret
            assert (
                decrypt_secret(app.state.settings, connection.encrypted_secret)["access_token"]
                == "fixture-access"
            )
        assert first.delete(path + f"/{connection_id}/session", headers=headers).status_code == 204
        assert first.get(path).json()[0]["status"] == "disconnected"


def queue_workflow(client, workspace, headers, nodes, edges):
    base = f"/api/v1/workspaces/{workspace}/workflows"
    body = {"name": "Connected report", "graph": {"nodes": nodes, "edges": edges}}
    result = client.post(base, headers=headers, json=body)
    assert result.status_code == 201, result.text
    assert result.json()["validation"]["ready"], result.text
    result = client.post(
        f"{base}/{result.json()['id']}/runs", headers=headers, json={"expected_revision": 1}
    )
    assert result.status_code == 202, result.text
    return result.json()["id"]


def node(node_id, kind, operation=None, connection_id=None, **config):
    return {
        "id": node_id,
        "type": kind,
        "version": 1,
        "config": config,
        "operation": operation,
        "connection_id": connection_id,
    }


def edge(source, target):
    return {"from": source, "to": target, "port": "main"}


def test_uncertain_write_is_not_replayed(client, sessions, app):
    workspace, headers = create_account(client, "write-owner")
    google = create_connected(sessions, app.state.settings, workspace, "google", "Test Sheets")
    run_id = queue_workflow(
        client,
        workspace,
        headers,
        [
            node("start", "manual_trigger"),
            node(
                "append",
                "google_sheets",
                "append_rows",
                google,
                spreadsheet_id="book",
                range="Sales!A1",
                rows=[[1]],
            ),
        ],
        [edge("start", "append")],
    )
    calls = []

    def timeout(request):
        calls.append(request.method)
        raise httpx.ReadTimeout("private detail", request=request)

    runner = RunActivities(sessions, app.state.settings)
    runner.plan(run_id)
    runner.step(StepRequest(run_id, "start", []))
    connectors = ConnectorActivities(sessions, app.state.settings, httpx.MockTransport(timeout))
    request = StepRequest(run_id, "append", ["start"])
    assert connectors.execute(request).review_required
    assert connectors.execute(request).review_required
    assert calls == ["POST"]
    with sessions() as db:
        assert db.get_one(ActionAttempt, (run_id, "append")).status == "needs_review"


@pytest.mark.skipif(
    not os.environ.get("FLOWCRAFT_TEST_TEMPORAL_ADDRESS"),
    reason="dedicated Temporal server required",
)
def test_cross_provider_workflow_routes_outputs_between_temporal_workers(client, sessions, app):
    workspace, headers = create_account(client, "connected-runtime")
    settings = app.state.settings.model_copy(
        update={
            "temporal_workflow_queue": "test-workflows-" + uuid4().hex,
            "temporal_connector_queue": "test-connectors-" + uuid4().hex,
        }
    )
    google = create_connected(sessions, settings, workspace, "google", "Test Sheets")
    microsoft = create_connected(sessions, settings, workspace, "microsoft", "Test Excel")
    run_id = queue_workflow(
        client,
        workspace,
        headers,
        [
            node("start", "manual_trigger"),
            node(
                "read",
                "google_sheets",
                "read_range",
                google,
                spreadsheet_id="book",
                range="Sales!A1",
            ),
            node(
                "append",
                "excel_online",
                "append_table_rows",
                microsoft,
                drive_id="drive",
                workbook_id="book",
                table_id="table",
                rows={"$ref": "read.rows"},
            ),
        ],
        [edge("start", "read"), edge("read", "append")],
    )

    def provider(request):
        assert request.headers["authorization"] == "Bearer fixture-access"
        if request.url.host == "sheets.googleapis.com":
            assert request.method == "GET"
            return httpx.Response(200, json={"values": [["Report", 42]]})
        assert request.url.host == "graph.microsoft.com"
        assert request.url.path.endswith("/rows/add")
        assert json.loads(request.content) == {"values": [["Report", 42]]}
        return httpx.Response(201, json={})

    async def verify():
        temporal = await Client.connect(
            os.environ["FLOWCRAFT_TEST_TEMPORAL_ADDRESS"], namespace=settings.temporal_namespace
        )
        run = RunActivities(sessions, settings)
        connector = ConnectorActivities(sessions, settings, httpx.MockTransport(provider))
        with ThreadPoolExecutor(max_workers=4) as threads:
            primary = Worker(
                temporal,
                task_queue=settings.temporal_workflow_queue,
                workflows=[Interpreter],
                activities=[run.plan, run.step, run.skip, run.finish],
                activity_executor=threads,
                max_concurrent_activities=4,
            )
            secondary = Worker(
                temporal,
                task_queue=settings.temporal_connector_queue,
                activities=[connector.execute],
                activity_executor=threads,
                max_concurrent_activities=4,
            )
            async with primary, secondary:
                for event in claim(sessions):
                    await deliver(temporal, sessions, settings, event)
                await asyncio.wait_for(
                    temporal.get_workflow_handle("flowcraft:" + run_id).result(), 60
                )

    asyncio.run(verify())
    with sessions() as db:
        assert db.get_one(Run, run_id).status == "succeeded"
        assert db.get_one(ActionAttempt, (run_id, "append")).status == "succeeded"
    result = client.get(f"/api/v1/workspaces/{workspace}/runs/{run_id}").json()
    assert result["nodes"][-1]["data"] == {"row_count": 1}


def test_connection_grants_are_workspace_scoped(app, sessions):
    with TestClient(app) as owner, TestClient(app) as editor:
        workspace, headers = create_account(owner, "grant-owner")
        editor_workspace, _ = create_account(editor, "grant-editor")
        connection_id = create_connected(
            sessions, app.state.settings, workspace, "google", "Shared fixture"
        )
        base = f"/api/v1/workspaces/{workspace}"
        member = owner.put(
            base + "/members",
            headers=headers,
            json={"email": "grant-editor@example.com", "role": "editor"},
        )
        assert member.status_code == 200
        collections = base + "/connections"
        assert editor.get(collections).json() == []
        grant = collections + f"/{connection_id}/grants/{member.json()['user_id']}"
        assert owner.put(grant, headers=headers, json={"enabled": True}).status_code == 204
        assert editor.get(collections).json()[0]["id"] == connection_id
        assert editor.get(f"/api/v1/workspaces/{editor_workspace}/connections").json() == []
        assert owner.put(grant, headers=headers, json={"enabled": False}).status_code == 204
        assert editor.get(collections).json() == []
