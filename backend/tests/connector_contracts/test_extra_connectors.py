import json

import httpx
import pytest

from flowcraft.connectors.destinations import HTTPAdapter
from flowcraft.connectors.http import ProviderError
from flowcraft.connectors.service import operation_adapter
from flowcraft.connectors.smtp import SMTPAdapter
from flowcraft.workflows.catalog import OPERATIONS

ROW = {"id": "1", "name": "Fixture"}
MAIL = {"to": ["ops@example.com"], "subject": "Complete", "body": "Ready."}
REPO = {"owner": "demo", "repo": "tasks"}
CASES = [
    (
        "slack",
        "list_channels",
        {},
        "GET",
        "/api/conversations.list",
        {"ok": True, "channels": [ROW], "response_metadata": {"next_cursor": "next"}},
        {"channels": [ROW], "next_cursor": "next"},
    ),
    (
        "slack",
        "post_message",
        {"channel_id": "one", "text": "Ready"},
        "POST",
        "/api/chat.postMessage",
        {"ok": True, "ts": "1000.23"},
        {"message_id": "1000.23"},
    ),
    ("notion", "get_page", {"page_id": "1"}, "GET", "/v1/pages/1", ROW, {"page": ROW}),
    (
        "notion",
        "query_data_source",
        {"data_source_id": "1"},
        "POST",
        "/v1/data_sources/1/query",
        {"results": [ROW], "next_cursor": "next"},
        {"records": [ROW], "next_cursor": "next"},
    ),
    (
        "notion",
        "create_page",
        {"data_source_id": "1", "properties": {}},
        "POST",
        "/v1/pages",
        ROW,
        {"page_id": "1"},
    ),
    (
        "github",
        "list_issues",
        REPO,
        "GET",
        "/repos/demo/tasks/issues",
        [ROW],
        {"issues": [ROW], "next_cursor": "2"},
    ),
    (
        "github",
        "create_issue",
        {**REPO, "title": "Review"},
        "POST",
        "/repos/demo/tasks/issues",
        {"number": 4},
        {"issue_number": 4},
    ),
    (
        "github",
        "add_comment",
        {**REPO, "issue_number": 4, "body": "Update"},
        "POST",
        "/repos/demo/tasks/issues/4/comments",
        {"id": 5},
        {"comment_id": 5},
    ),
    (
        "jira_cloud",
        "list_projects",
        {},
        "GET",
        "/rest/api/3/project/search",
        {"isLast": True, "values": [ROW]},
        {"projects": [ROW], "next_cursor": None},
    ),
    (
        "jira_cloud",
        "get_issue",
        {"issue_key": "DEMO-4"},
        "GET",
        "/rest/api/3/issue/DEMO-4",
        ROW,
        {"issue": ROW},
    ),
    (
        "jira_cloud",
        "create_issue",
        {
            "project_key": "DEMO",
            "issue_type_id": "101",
            "summary": "Review",
            "description": "Details",
        },
        "POST",
        "/rest/api/3/issue",
        {"key": "DEMO-4"},
        {"issue_key": "DEMO-4"},
    ),
    ("trello", "list_boards", {}, "GET", "/1/members/me/boards", [ROW], {"boards": [ROW]}),
    (
        "trello",
        "list_lists",
        {"board_id": "1"},
        "GET",
        "/1/boards/1/lists",
        [ROW],
        {"lists": [ROW]},
    ),
    (
        "trello",
        "create_card",
        {"list_id": "1", "name": "Review"},
        "POST",
        "/1/cards",
        ROW,
        {"card_id": "1"},
    ),
    (
        "trello",
        "move_card",
        {"card_id": "1", "list_id": "2"},
        "PUT",
        "/1/cards/1",
        ROW,
        {"card_id": "1"},
    ),
    (
        "discord",
        "post_message",
        {"text": "Ready"},
        "POST",
        "/api/webhooks/123/fixture",
        ROW,
        {"message_id": "1"},
    ),
]


@pytest.mark.parametrize(
    "node_type,op,config,method,path,response,expected",
    CASES,
    ids=[f"{node}/{op}" for node, op, *_ in CASES],
)
def test_static_connector_operation(node_type, op, config, method, path, response, expected):
    specification = OPERATIONS[(node_type, 1, op)]

    def respond(request):
        assert (request.method, request.url.path) == (method, path)
        if node_type == "notion":
            assert request.headers["Notion-Version"] == "2025-09-03"
        if node_type == "jira_cloud":
            assert request.headers["Authorization"].startswith("Basic ")
            if op == "create_issue":
                assert json.loads(request.content)["fields"]["description"]["type"] == "doc"
        if node_type == "trello":
            assert request.url.params["key"] == "fixture-key"
        if node_type == "discord":
            assert request.url.params["wait"] == "true"
            assert "Authorization" not in request.headers
        return httpx.Response(
            200, json=response, headers={"Link": '<https://api.github.com/page>; rel="next"'}
        )

    credentials = {
        "token": "fixture-token",
        "site": "demo.atlassian.net",
        "email": "test@example.com",
        "api_key": "fixture-key",
        "url": "https://discord.com/api/webhooks/123/fixture",
    }
    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        adapter = operation_adapter(specification.credential, client, credentials)
        result = adapter.execute(
            node_type, op, specification.config.model_validate(config).model_dump(mode="json"), None
        )
        assert specification.output.model_validate(result).model_dump(mode="json") == expected


def test_http_redirect_checks_destinations_and_strips_authentication(monkeypatch):
    calls = []

    def request(method, parsed, host, port, headers, payload):
        calls.append((host, headers))
        if host == "first.example.com":
            return 302, {"Location": "https://second.example.com/data"}, b""
        return 200, {}, b'{"status":"ok","token":"fixture-secret","private":"not selected"}'

    monkeypatch.setattr("flowcraft.connectors.destinations.send_pinned", request)
    payload = {
        "method": "GET",
        "url": "https://first.example.com/report",
        "auth": "bearer",
        "response_fields": ["status", "token"],
    }
    creds = {"auth": "bearer", "token": "fixture-secret"}
    assert HTTPAdapter(creds, {"first.example.com", "second.example.com"}).execute(
        "http_request", "request", payload, None
    ) == {
        "status_code": 200,
        "body": {"status": "ok", "token": "[redacted]"},
    }
    assert calls == [
        ("first.example.com", {"Authorization": "Bearer fixture-secret"}),
        ("second.example.com", {}),
    ]
    with pytest.raises(ProviderError, match="workspace-approved"):
        HTTPAdapter(creds, {"first.example.com"}).execute("http_request", "request", payload, None)


def test_http_approval_does_not_allow_private_resolution(monkeypatch):
    from flowcraft.connectors.destinations import public_address

    monkeypatch.setattr(
        "socket.getaddrinfo", lambda *_args, **_kwargs: [(None, None, None, "", ("127.0.0.1", 80))]
    )
    with pytest.raises(ProviderError, match="public addresses"):
        public_address("approved.example.com", 80)


def test_smtp_connection_and_send(monkeypatch):
    messages = []

    class SMTP:
        def close(self):
            pass

        def send_message(self, message):
            messages.append(message)
            return {}

    monkeypatch.setattr(SMTPAdapter, "connect", lambda _: SMTP())
    adapter = SMTPAdapter({"from_address": "service@example.com"})
    assert adapter.execute("smtp_email", "test_connection", {}, None) == {"connected": True}
    assert adapter.execute("smtp_email", "send_email", MAIL, None) == {
        "accepted_recipients": MAIL["to"]
    }
    assert messages[0]["Subject"] == MAIL["subject"]


def test_contract_suite_covers_all_remaining_operations():
    actual = {(node, op) for node, op, *_ in CASES}
    actual |= {
        ("http_request", "request"),
        ("smtp_email", "test_connection"),
        ("smtp_email", "send_email"),
    }
    assert len(actual) == 19
    assert all((kind, 1, operation) in OPERATIONS for kind, operation in actual)
