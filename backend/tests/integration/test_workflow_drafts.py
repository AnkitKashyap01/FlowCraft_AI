from fastapi.testclient import TestClient

BASE = "/api/v1"
PASSWORD = "test-workflow-password"
DEMO = {
    "schema_version": 1,
    "nodes": [
        {"id": "start", "type": "manual_trigger", "version": 1, "config": {}},
        {
            "id": "map",
            "type": "set_fields",
            "version": 1,
            "config": {
                "mode": "replace",
                "fields": {"status": "received", "payload": {"$ref": "start.payload"}},
            },
        },
    ],
    "edges": [{"from": "start", "port": "main", "to": "map"}],
    "layout": {"start": {"x": 0, "y": 0}, "map": {"x": 250, "y": 0}},
}


def create_account(client, username):
    account = client.post(
        BASE + "/auth/register",
        json={
            "name": username,
            "email": username + "@example.com",
            "password": PASSWORD,
            "workspace_name": username,
        },
    )
    assert account.status_code == 201, account.text
    login = client.post(
        BASE + "/auth/login",
        json={
            "email": username + "@example.com",
            "password": PASSWORD,
        },
    )
    assert login.status_code == 200
    return account.json()["workspace_id"], {"X-CSRF-Token": login.json()["csrf_token"]}


def test_edit_validate_publish_and_preserve_version(client):
    workspace, headers = create_account(client, "workflow-owner")
    listing = f"{BASE}/workspaces/{workspace}/workflows"
    catalog = client.get(BASE + "/catalog/operations")
    assert catalog.status_code == 200
    assert len({operation["node_type"] for operation in catalog.json()}) == 32
    result = client.post(listing, headers=headers, json={"name": "Example"})
    assert result.status_code == 201, result.text
    path = listing + "/" + result.json()["id"]
    assert not result.json()["validation"]["ready"]
    draft = client.patch(path, headers=headers, json={"expected_revision": 1, "graph": DEMO})
    assert draft.status_code == 200, draft.text
    assert draft.json()["revision"] == 2
    reloaded = client.get(path).json()
    assert reloaded["graph"]["layout"] == DEMO["layout"]
    assert reloaded["graph"]["edges"] == DEMO["edges"]
    assert client.post(path + "/validate", json={"expected_revision": 2}).json()["ready"]
    conflict = client.patch(path, headers=headers, json={"expected_revision": 1, "name": "Stale"})
    assert conflict.status_code == 409
    assert conflict.json()["code"] == "stale_revision"
    version = client.post(path + "/publish", headers=headers, json={"expected_revision": 2})
    assert version.status_code == 200, version.text
    assert version.json()["graph"] == reloaded["graph"]
    assert (
        client.post(path + "/publish", headers=headers, json={"expected_revision": 2}).json()
        == version.json()
    )
    invalid = {"nodes": DEMO["nodes"], "edges": [{"from": "start", "port": "missing", "to": "map"}]}
    changed = client.patch(
        path,
        headers=headers,
        json={"expected_revision": 2, "graph": invalid, "name": "Updated"},
    )
    assert changed.status_code == 200
    assert "invalid_port" in {item["code"] for item in changed.json()["validation"]["requirements"]}
    assert (
        client.post(path + "/publish", headers=headers, json={"expected_revision": 3}).status_code
        == 422
    )
    assert client.get(path + "/versions").json() == [version.json()]


def test_workspace_isolation_and_owner_only_publishing(app):
    with TestClient(app) as first, TestClient(app) as second:
        workspace, first_headers = create_account(first, "first")
        _, second_headers = create_account(second, "second")
        base = f"{BASE}/workspaces/{workspace}"
        workflow = first.post(
            base + "/workflows", headers=first_headers, json={"name": "Private", "graph": DEMO}
        ).json()
        path = base + "/workflows/" + workflow["id"]
        assert second.get(path).status_code == 404
        role_update = {"email": "second@example.com", "role": "viewer"}
        assert (
            first.put(base + "/members", headers=first_headers, json=role_update).status_code == 200
        )
        assert second.get(path).status_code == 200
        assert (
            second.patch(
                path, headers=second_headers, json={"expected_revision": 1, "name": "Unallowed"}
            ).status_code
            == 403
        )
        role_update["role"] = "editor"
        assert (
            first.put(base + "/members", headers=first_headers, json=role_update).status_code == 200
        )
        assert (
            second.patch(
                path, headers=second_headers, json={"expected_revision": 1, "name": "Edited"}
            ).status_code
            == 200
        )
        assert (
            second.post(
                path + "/publish", headers=second_headers, json={"expected_revision": 2}
            ).status_code
            == 403
        )
