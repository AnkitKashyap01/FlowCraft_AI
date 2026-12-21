import json
from collections import deque

import httpx
import pytest

from flowcraft.connectors.http import ProviderError
from flowcraft.connectors.service import OAUTH_KINDS, adapter_for
from flowcraft.workflows.catalog import OPERATIONS

MAIL = {"to": ["demo@example.com"], "subject": "Status", "body": "Ready"}
ROWS = {"rows": [[1, 2]]}
SHEET = {"spreadsheet_id": "book", "range": "Sales!A1"}
FILE = {"file_id": "file"}
UPLOAD = {"folder_id": "folder", "artifact_id": "artifact", "filename": "report.txt"}
RANGE = {"from": "2030-01-01T01:00:00Z", "to": "2030-01-01T02:00:00Z"}
EVENT = {"start_at": RANGE["from"], "end_at": RANGE["to"], "timezone": "UTC", "title": "Review"}
WORKBOOK = {"drive_id": "drive", "workbook_id": "book"}
TABLE = {**WORKBOOK, "table_id": "table"}
TEAM = {"team_id": "team"}
LIST = {"site_id": "site", "list_id": "list"}
RECORD = {"id": "one", "name": "One"}
GOOGLE_PAGE = {"nextPageToken": "next"}
RESOURCE_DOWNLOAD = "https://test.sharepoint.com/shared/file"

CASES = [
    (
        "google_sheets",
        "list_tabs",
        {"spreadsheet_id": "book"},
        [
            (
                "GET",
                "/v4/spreadsheets/book",
                {"sheets": [{"properties": {"sheetId": 1, "title": "Sales"}}]},
            )
        ],
        {"tabs": [{"sheetId": 1, "title": "Sales"}]},
    ),
    (
        "google_sheets",
        "read_range",
        SHEET,
        [("GET", "/v4/spreadsheets/book/values/Sales!A1", {"values": [[1, 2]]})],
        ROWS,
    ),
    (
        "google_sheets",
        "append_rows",
        SHEET | ROWS,
        [
            (
                "POST",
                "/v4/spreadsheets/book/values/Sales!A1:append",
                {"updates": {"updatedRange": "Sales!A1:B1", "updatedRows": 1}},
            )
        ],
        {"updated_range": "Sales!A1:B1", "row_count": 1},
    ),
    (
        "google_sheets",
        "update_range",
        SHEET | ROWS,
        [
            (
                "PUT",
                "/v4/spreadsheets/book/values/Sales!A1",
                {"updatedRange": "Sales!A1:B1", "updatedRows": 1},
            )
        ],
        {"updated_range": "Sales!A1:B1", "row_count": 1},
    ),
    (
        "gmail",
        "search_messages",
        {"query": "is:unread", "cursor": "previous"},
        [("GET", "/gmail/v1/users/me/messages", {"messages": [RECORD], **GOOGLE_PAGE})],
        {"messages": [RECORD], "next_cursor": "next"},
    ),
    (
        "gmail",
        "read_message",
        {"message_id": "one"},
        [("GET", "/gmail/v1/users/me/messages/one", RECORD)],
        {"message": RECORD},
    ),
    (
        "gmail",
        "send_email",
        MAIL,
        [("POST", "/gmail/v1/users/me/messages/send", RECORD)],
        {"message_id": "one"},
    ),
    (
        "google_drive",
        "list_files",
        {"folder_id": "folder"},
        [("GET", "/drive/v3/files", {"files": [RECORD], **GOOGLE_PAGE})],
        {"files": [RECORD], "next_cursor": "next"},
    ),
    (
        "google_drive",
        "download_file",
        FILE,
        [
            (
                "GET",
                "/drive/v3/files/file",
                {"name": "Report", "mimeType": "application/vnd.google-apps.document"},
            ),
            ("GET", "/drive/v3/files/file/export", b"report"),
        ],
        {"artifact_id": "artifact"},
    ),
    (
        "google_drive",
        "upload_file",
        UPLOAD,
        [("POST", "/upload/drive/v3/files", RECORD)],
        {"file_id": "one"},
    ),
    (
        "google_calendar",
        "list_calendars",
        {},
        [("GET", "/calendar/v3/users/me/calendarList", {"items": [RECORD]})],
        {"calendars": [RECORD], "next_cursor": None},
    ),
    (
        "google_calendar",
        "list_events",
        {"calendar_id": "primary", **RANGE},
        [("GET", "/calendar/v3/calendars/primary/events", {"items": [RECORD]})],
        {"events": [RECORD], "next_cursor": None},
    ),
    (
        "google_calendar",
        "create_event",
        {"calendar_id": "primary", **EVENT},
        [("POST", "/calendar/v3/calendars/primary/events", RECORD)],
        {"event_id": "one"},
    ),
    (
        "google_docs",
        "read_document",
        {"document_id": "one"},
        [("GET", "/v1/documents/one", RECORD)],
        {"document": RECORD},
    ),
    (
        "google_docs",
        "create_document",
        {"title": "Report"},
        [("POST", "/v1/documents", {"documentId": "one"})],
        {"document_id": "one"},
    ),
    (
        "google_docs",
        "append_text",
        {"document_id": "one", "text": "Report"},
        [("POST", "/v1/documents/one:batchUpdate", {})],
        {"document_id": "one"},
    ),
    (
        "outlook",
        "list_messages",
        {"folder_id": "inbox"},
        [("GET", "/v1.0/me/mailFolders/inbox/messages", {"value": [RECORD]})],
        {"messages": [RECORD], "next_cursor": None},
    ),
    (
        "outlook",
        "read_message",
        {"message_id": "one"},
        [("GET", "/v1.0/me/messages/one", RECORD)],
        {"message": RECORD},
    ),
    ("outlook", "send_email", MAIL, [("POST", "/v1.0/me/sendMail", 202)], {"accepted": True}),
    (
        "excel_online",
        "list_tables",
        WORKBOOK,
        [("GET", "/v1.0/drives/drive/items/book/workbook/tables", {"value": [RECORD]})],
        {"tables": [RECORD]},
    ),
    (
        "excel_online",
        "read_table_rows",
        TABLE,
        [
            (
                "GET",
                "/v1.0/drives/drive/items/book/workbook/tables/table/rows",
                {"value": [{"values": [[1, 2]]}]},
            )
        ],
        {**ROWS, "next_cursor": None},
    ),
    (
        "excel_online",
        "append_table_rows",
        TABLE | ROWS,
        [("POST", "/v1.0/drives/drive/items/book/workbook/tables/table/rows/add", {})],
        {"row_count": 1},
    ),
    (
        "onedrive",
        "list_items",
        {"drive_id": "drive", "folder_id": "folder"},
        [("GET", "/v1.0/drives/drive/items/folder/children", {"value": [RECORD]})],
        {"items": [RECORD], "next_cursor": None},
    ),
    (
        "onedrive",
        "download_file",
        {"drive_id": "drive", **FILE},
        [
            ("GET", "/v1.0/drives/drive/items/file", {"name": "Report"}),
            ("GET", "/v1.0/drives/drive/items/file/content", RESOURCE_DOWNLOAD),
            ("GET", "/shared/file", b"report"),
        ],
        {"artifact_id": "artifact"},
    ),
    (
        "onedrive",
        "upload_file",
        {"drive_id": "drive", **UPLOAD},
        [("PUT", "/v1.0/drives/drive/items/folder:/report.txt:/content", RECORD)],
        {"file_id": "one"},
    ),
    (
        "microsoft_teams",
        "list_teams",
        {},
        [("GET", "/v1.0/me/joinedTeams", {"value": [RECORD]})],
        {"teams": [RECORD], "next_cursor": None},
    ),
    (
        "microsoft_teams",
        "list_channels",
        TEAM,
        [("GET", "/v1.0/teams/team/channels", {"value": [RECORD]})],
        {"channels": [RECORD], "next_cursor": None},
    ),
    (
        "microsoft_teams",
        "post_channel_message",
        {**TEAM, "channel_id": "channel", "text": "Ready"},
        [("POST", "/v1.0/teams/team/channels/channel/messages", RECORD)],
        {"message_id": "one"},
    ),
    (
        "sharepoint",
        "search_sites",
        {"query": "test"},
        [("GET", "/v1.0/sites", {"value": [RECORD]})],
        {"sites": [RECORD], "next_cursor": None},
    ),
    (
        "sharepoint",
        "list_lists",
        {"site_id": "site"},
        [("GET", "/v1.0/sites/site/lists", {"value": [RECORD]})],
        {"lists": [RECORD], "next_cursor": None},
    ),
    (
        "sharepoint",
        "list_items",
        LIST,
        [("GET", "/v1.0/sites/site/lists/list/items", {"value": [RECORD]})],
        {"items": [RECORD], "next_cursor": None},
    ),
    (
        "sharepoint",
        "create_item",
        {**LIST, "fields": {"Title": "Test"}},
        [("POST", "/v1.0/sites/site/lists/list/items", RECORD)],
        {"item_id": "one"},
    ),
]


class Artifacts:
    def get(self, artifact_id):
        assert artifact_id == "artifact"
        return b"report", "text/plain"

    def put(self, data, filename, media_type):
        assert data == b"report"
        assert filename == "Report"
        assert media_type == "text/plain"
        return "artifact"


@pytest.mark.parametrize(
    "node_type,operation,config,calls,expected", CASES, ids=[f"{n}/{o}" for n, o, *_ in CASES]
)
def test_connector_contract(node_type, operation, config, calls, expected):
    spec = OPERATIONS[(node_type, 1, operation)]
    remaining = deque(calls)

    def reply(request):
        method, path, response = remaining.popleft()
        assert (request.method, request.url.path) == (method, path)
        if request.url.host == "test.sharepoint.com":
            assert "authorization" not in request.headers
        else:
            assert request.headers["authorization"] == "Bearer fixture-token"
        if operation == "search_messages":
            assert request.url.params["pageToken"] == "previous"
            assert request.url.params["q"] == "is:unread"
        if operation == "append_rows":
            assert request.url.params["valueInputOption"] == "RAW"
            assert json.loads(request.content)["values"] == ROWS["rows"]
        if operation == "send_email" and node_type == "outlook":
            assert (
                json.loads(request.content)["message"]["toRecipients"][0]["emailAddress"]["address"]
                == MAIL["to"][0]
            )
        if isinstance(response, bytes):
            return httpx.Response(200, content=response, headers={"Content-Type": "text/plain"})
        if isinstance(response, str):
            return httpx.Response(302, headers={"Location": response})
        if isinstance(response, int):
            return httpx.Response(response)
        return httpx.Response(200, json=response)

    with httpx.Client(transport=httpx.MockTransport(reply)) as client:
        adapter = adapter_for(
            spec.credential, client, "fixture-token", writes=spec.access == "write"
        )
        parsed = spec.config.model_validate(config).model_dump(mode="json")
        result = adapter.execute(node_type, operation, parsed, Artifacts())
        assert spec.output.model_validate(result).model_dump(mode="json") == expected
        assert not remaining


def test_every_google_microsoft_operation_is_covered():
    assert {(kind, verb) for kind, verb, *_ in CASES} == {
        (op.node_type, op.name) for op in OPERATIONS.values() if op.credential in OAUTH_KINDS
    }


@pytest.mark.parametrize(
    "status,code",
    [
        (401, "connection_expired"),
        (403, "provider_permission_denied"),
        (429, "provider_throttled"),
        (500, "provider_unavailable"),
    ],
)
def test_provider_errors_are_sanitized(status, code):
    with httpx.Client(
        transport=httpx.MockTransport(
            lambda _: httpx.Response(status, json={"message": "private result"})
        )
    ) as client:
        adapter = adapter_for("google", client, "fixture-token")
        with pytest.raises(ProviderError) as problem:
            adapter.sheets("read_range", SHEET)
    assert problem.value.code == code
    assert "private result" not in problem.value.message


def test_microsoft_pagination_is_bound_to_endpoint():
    with httpx.Client(
        transport=httpx.MockTransport(lambda _: pytest.fail("No foreign requests should be sent"))
    ) as client:
        adapter = adapter_for("microsoft", client, "fixture-token")
        with pytest.raises(ProviderError, match="Reload the resource list"):
            adapter.teams("list_teams", {"cursor": "https://graph.microsoft.com/v1.0/me/messages"})
