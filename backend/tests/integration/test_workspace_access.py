from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient
from sqlalchemy import select

from flowcraft.db.models import LoginSession, User
from flowcraft.workspaces.accounts import create_owner, passwords

PASSWORD = "test-passphrase-only"
ORIGIN = {"Origin": "http://localhost:5173"}
API = "/api/v1"


def register(client, username):
    response = client.post(
        API + "/auth/register",
        json={
            "email": username + "@example.com",
            "name": username,
            "workspace_name": username + " workspace",
            "password": PASSWORD,
        },
        headers=ORIGIN,
    )
    assert response.status_code == 201, response.text
    return response.json()


def login(client, username):
    response = client.post(
        API + "/auth/login",
        json={"email": username + "@example.com", "password": PASSWORD},
        headers=ORIGIN,
    )
    assert response.status_code == 200, response.text
    return response


def test_bootstrap_login_expiration_and_logout(client, sessions):
    with sessions() as db:
        owner, workspace = create_owner(
            db, name="Owner", email="Owner@example.com", password=PASSWORD, workspace_name="Main"
        )
        stored = db.get_one(User, owner.id)
        assert stored.password_hash != PASSWORD and passwords.verify(PASSWORD, stored.password_hash)
    assert client.get("/healthz").json() == {"status": "ok"}
    assert client.get(API + "/auth/session").status_code == 401
    response = login(client, "OWNER")
    assert "HttpOnly" in response.headers["set-cookie"]
    assert "SameSite=lax" in response.headers["set-cookie"]
    assert response.headers["cache-control"] == "no-store"
    assert client.get(API + "/workspaces").json() == [
        {"id": workspace.id, "name": "Main", "role": "owner"}
    ]

    cookie = response.cookies["flowcraft_session"]
    with sessions() as db:
        record = db.scalars(select(LoginSession)).one()
        assert cookie != record.token_hash
        record.expires_at = datetime.now(UTC) - timedelta(seconds=1)
        db.commit()
    assert client.get(API + "/auth/session").status_code == 401

    csrf = login(client, "owner").json()["csrf_token"]
    assert client.delete(API + "/auth/session").status_code == 403
    assert client.delete(API + "/auth/session", headers={"X-CSRF-Token": csrf}).status_code == 204
    assert client.get(API + "/auth/session").status_code == 401


def test_cross_workspace_isolation_and_member_roles(app):
    with TestClient(app) as owner_client, TestClient(app) as member_client:
        owner = register(owner_client, "owner")
        member = register(member_client, "member")
        owner_csrf = login(owner_client, "owner").json()["csrf_token"]
        member_csrf = login(member_client, "member").json()["csrf_token"]
        owner_headers = {**ORIGIN, "X-CSRF-Token": owner_csrf}
        member_headers = {**ORIGIN, "X-CSRF-Token": member_csrf}
        path = API + "/workspaces/" + owner["workspace_id"]

        assert member_client.get(path).status_code == 404
        assert owner_client.get(API + "/workspaces/" + member["workspace_id"]).status_code == 404
        update = {"email": "member@example.com", "role": "viewer"}
        assert owner_client.put(path + "/members", json=update).status_code == 403
        response = owner_client.put(path + "/members", json=update, headers=owner_headers)
        assert response.status_code == 200
        assert member_client.get(path).json()["role"] == "viewer"
        assert member_client.get(path + "/members").status_code == 403
        assert (
            member_client.put(path + "/members", json=update, headers=member_headers).status_code
            == 403
        )

        update["role"] = "editor"
        assert (
            owner_client.put(path + "/members", json=update, headers=owner_headers).status_code
            == 200
        )
        assert member_client.get(path).json()["role"] == "editor"

        last_owner = path + "/members/" + owner["user_id"]
        assert owner_client.delete(last_owner, headers=owner_headers).json()["code"] == "last_owner"
        target = path + "/members/" + member["user_id"]
        assert owner_client.delete(target, headers=owner_headers).status_code == 204
        assert member_client.get(path).status_code == 404


def test_cross_origin_and_error_payload(client):
    result = client.post(
        API + "/auth/login",
        json={"email": "user@example.com", "password": PASSWORD},
        headers={"Origin": "https://untrusted.example"},
    )
    assert result.status_code == 403
    assert result.json()["code"] == "origin_rejected"
    assert result.json()["request_id"] == result.headers["X-Request-ID"]
    invalid = client.post(API + "/auth/login", json={"email": "broken", "password": ""})
    assert invalid.status_code == 422
    assert invalid.json()["field_errors"]
    assert "broken" not in invalid.text
