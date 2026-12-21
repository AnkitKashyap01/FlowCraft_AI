from typing import Literal

from pydantic import JsonValue

from flowcraft.workflows.node_types import (
    Recipients,
    Record,
    Records,
    Rows,
    Text,
    Timestamp,
    Timezone,
)
from flowcraft.workflows.operation import Operation
from flowcraft.workflows.operation import optional as opt
from flowcraft.workflows.operation import required as req

PAGE = opt(cursor=Text)
CURSOR = {"next_cursor": str | None}
MAIL = {**req(to=Recipients, subject=Text, body=Text), "format": (Literal["text", "html"], "text")}
BOOK = req(drive_id=Text, workbook_id=Text)
REPO = req(owner=Text, repo=Text)
Method = Literal["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"]
Auth = Literal["none", "basic", "bearer", "api_key", "oauth2"]


def connection_operations(node_type, credential, operations):
    return [
        Operation(
            node_type, inputs, outputs, "connector", name, credential=credential, access=access
        )
        for name, inputs, outputs, access in operations
    ]


def read(name, inputs, outputs):
    return name, inputs, outputs, "read"


def write(name, inputs, outputs):
    return name, inputs, outputs, "write"


CONNECTOR_OPERATIONS = [
    *connection_operations(
        "google_sheets",
        "google",
        [
            read("list_tabs", req(spreadsheet_id=Text), {"tabs": Records}),
            read("read_range", req(spreadsheet_id=Text, range=Text), {"rows": Rows}),
            write(
                "append_rows",
                req(spreadsheet_id=Text, range=Text, rows=Rows),
                {"updated_range": Text, "row_count": int},
            ),
            write(
                "update_range",
                req(spreadsheet_id=Text, range=Text, rows=Rows),
                {"updated_range": Text, "row_count": int},
            ),
        ],
    ),
    *connection_operations(
        "gmail",
        "google",
        [
            read("search_messages", {**req(query=Text), **PAGE}, {"messages": Records, **CURSOR}),
            read("read_message", req(message_id=Text), {"message": Record}),
            write("send_email", MAIL, {"message_id": Text}),
        ],
    ),
    *connection_operations(
        "google_drive",
        "google",
        [
            read("list_files", {**req(folder_id=Text), **PAGE}, {"files": Records, **CURSOR}),
            read("download_file", req(file_id=Text), {"artifact_id": Text}),
            write(
                "upload_file",
                req(folder_id=Text, artifact_id=Text, filename=Text),
                {"file_id": Text},
            ),
        ],
    ),
    *connection_operations(
        "google_calendar",
        "google",
        [
            read("list_calendars", PAGE, {"calendars": Records, **CURSOR}),
            read(
                "list_events",
                {**req(calendar_id=Text, **{"from": Timestamp, "to": Timestamp}), **PAGE},
                {"events": Records, **CURSOR},
            ),
            write(
                "create_event",
                req(
                    calendar_id=Text,
                    title=Text,
                    start_at=Timestamp,
                    end_at=Timestamp,
                    timezone=Timezone,
                ),
                {"event_id": Text},
            ),
        ],
    ),
    *connection_operations(
        "google_docs",
        "google",
        [
            read("read_document", req(document_id=Text), {"document": Record}),
            write("create_document", req(title=Text), {"document_id": Text}),
            write("append_text", req(document_id=Text, text=Text), {"document_id": Text}),
        ],
    ),
    *connection_operations(
        "outlook",
        "microsoft",
        [
            read("list_messages", {**req(folder_id=Text), **PAGE}, {"messages": Records, **CURSOR}),
            read("read_message", req(message_id=Text), {"message": Record}),
            write("send_email", MAIL, {"accepted": bool}),
        ],
    ),
    *connection_operations(
        "excel_online",
        "microsoft",
        [
            read("list_tables", BOOK, {"tables": Records}),
            read(
                "read_table_rows", {**BOOK, **req(table_id=Text), **PAGE}, {"rows": Rows, **CURSOR}
            ),
            write(
                "append_table_rows", {**BOOK, **req(table_id=Text, rows=Rows)}, {"row_count": int}
            ),
        ],
    ),
    *connection_operations(
        "onedrive",
        "microsoft",
        [
            read(
                "list_items",
                {**req(drive_id=Text, folder_id=Text), **PAGE},
                {"items": Records, **CURSOR},
            ),
            read("download_file", req(drive_id=Text, file_id=Text), {"artifact_id": Text}),
            write(
                "upload_file",
                req(drive_id=Text, folder_id=Text, artifact_id=Text, filename=Text),
                {"file_id": Text},
            ),
        ],
    ),
    *connection_operations(
        "microsoft_teams",
        "microsoft",
        [
            read("list_teams", PAGE, {"teams": Records, **CURSOR}),
            read("list_channels", {**req(team_id=Text), **PAGE}, {"channels": Records, **CURSOR}),
            write(
                "post_channel_message",
                req(team_id=Text, channel_id=Text, text=Text),
                {"message_id": Text},
            ),
        ],
    ),
    *connection_operations(
        "sharepoint",
        "microsoft",
        [
            read("search_sites", {**req(query=Text), **PAGE}, {"sites": Records, **CURSOR}),
            read("list_lists", {**req(site_id=Text), **PAGE}, {"lists": Records, **CURSOR}),
            read(
                "list_items",
                {**req(site_id=Text, list_id=Text), **PAGE},
                {"items": Records, **CURSOR},
            ),
            write("create_item", req(site_id=Text, list_id=Text, fields=Record), {"item_id": Text}),
        ],
    ),
    *connection_operations(
        "slack",
        "slack",
        [
            read("list_channels", PAGE, {"channels": Records, **CURSOR}),
            write("post_message", req(channel_id=Text, text=Text), {"message_id": Text}),
        ],
    ),
    *connection_operations(
        "notion",
        "notion",
        [
            read("get_page", req(page_id=Text), {"page": Record}),
            read(
                "query_data_source",
                {**req(data_source_id=Text), **opt(filter=Record), **PAGE},
                {"records": Records, **CURSOR},
            ),
            write("create_page", req(data_source_id=Text, properties=Record), {"page_id": Text}),
        ],
    ),
    *connection_operations(
        "github",
        "github",
        [
            read("list_issues", {**REPO, **PAGE}, {"issues": Records, **CURSOR}),
            write(
                "create_issue", {**REPO, **req(title=Text), **opt(body=str)}, {"issue_number": int}
            ),
            write("add_comment", {**REPO, **req(issue_number=int, body=Text)}, {"comment_id": int}),
        ],
    ),
    *connection_operations(
        "jira_cloud",
        "jira",
        [
            read("list_projects", PAGE, {"projects": Records, **CURSOR}),
            read("get_issue", req(issue_key=Text), {"issue": Record}),
            write(
                "create_issue",
                {**req(project_key=Text, issue_type_id=Text, summary=Text), **opt(description=str)},
                {"issue_key": Text},
            ),
        ],
    ),
    *connection_operations(
        "trello",
        "trello",
        [
            read("list_boards", {}, {"boards": Records}),
            read("list_lists", req(board_id=Text), {"lists": Records}),
            write(
                "create_card",
                {**req(list_id=Text, name=Text), **opt(description=str)},
                {"card_id": Text},
            ),
            write("move_card", req(card_id=Text, list_id=Text), {"card_id": Text}),
        ],
    ),
    *connection_operations(
        "discord",
        "discord_webhook",
        [
            write("post_message", req(text=Text), {"message_id": Text}),
        ],
    ),
    *connection_operations(
        "http_request",
        "http",
        [
            write(
                "request",
                {
                    **req(method=Method, url=Text, auth=Auth),
                    **opt(
                        headers=dict[str, str],
                        query=Record,
                        body=JsonValue,
                        response_fields=list[Text],
                    ),
                },
                {"status_code": int, "body": JsonValue},
            ),
        ],
    ),
    *connection_operations(
        "smtp_email",
        "smtp",
        [
            read("test_connection", {}, {"connected": bool}),
            write("send_email", MAIL, {"accepted_recipients": list[Text]}),
        ],
    ),
]
