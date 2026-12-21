import base64
import json
from email.message import EmailMessage
from uuid import uuid4

from flowcraft.artifacts.storage import ArtifactStore
from flowcraft.connectors.http import ProviderError, ProviderHTTP, segment

SHEETS = "https://sheets.googleapis.com/v4/spreadsheets"
GMAIL = "https://gmail.googleapis.com/gmail/v1/users/me/messages"
DRIVE = "https://www.googleapis.com/drive/v3/files"
DRIVE_UPLOAD = "https://www.googleapis.com/upload/drive/v3/files"
CALENDAR = "https://www.googleapis.com/calendar/v3"
DOCS = "https://docs.googleapis.com/v1/documents"
DRIVE_TYPES = {
    "folders": "application/vnd.google-apps.folder",
    "spreadsheets": "application/vnd.google-apps.spreadsheet",
    "documents": "application/vnd.google-apps.document",
}
GOOGLE_EXPORT = {
    "application/vnd.google-apps.document": "text/plain",
    "application/vnd.google-apps.spreadsheet": "text/csv",
    "application/vnd.google-apps.presentation": "application/pdf",
}


def drive_term(value: str) -> str:
    return "'" + value.replace("\\", "\\\\").replace("'", "\\'") + "'"


def listed(data: dict, field: str) -> dict:
    return {field: data.get(field, []), "next_cursor": data.get("nextPageToken")}


class GoogleAdapter:
    def __init__(self, http: ProviderHTTP):
        self.http = http

    def test_connection(self) -> str:
        data = self.http.json("GET", "https://openidconnect.googleapis.com/v1/userinfo")
        return data.get("email") or data.get("name") or "Google account"

    def drive_list(self, query: str, cursor: str | None) -> dict:
        return self.http.json(
            "GET",
            DRIVE,
            params={
                "q": query + " and trashed = false",
                "pageSize": 100,
                "fields": "nextPageToken,files(id,name,mimeType,modifiedTime)",
                **({"pageToken": cursor} if cursor else {}),
            },
        )

    def discover_resources(self, resource: str, config: dict, cursor: str | None) -> dict:
        if resource in DRIVE_TYPES:
            raw = self.drive_list("mimeType = " + drive_term(DRIVE_TYPES[resource]), cursor)
            records = raw.get("files", [])
        elif resource == "calendars":
            raw = self.calendar("list_calendars", {"cursor": cursor})
            records = [
                {"id": item["id"], "name": item.get("summary", item["id"])}
                for item in raw["calendars"]
            ]
        elif resource == "tabs" and config.get("spreadsheet_id"):
            raw = self.sheets("list_tabs", config)
            records = [{"id": str(item["sheetId"]), "name": item["title"]} for item in raw["tabs"]]
        else:
            raise ProviderError("resource_context_required", "Select the parent resource first.")
        return {
            "items": [
                {"id": str(item["id"]), "name": str(item.get("name", item["id"]))}
                for item in records
            ],
            "next_cursor": raw.get("next_cursor", raw.get("nextPageToken")),
        }

    def execute(
        self, node_type: str, operation: str, config: dict, artifacts: ArtifactStore
    ) -> dict:
        if node_type == "google_sheets":
            return self.sheets(operation, config)
        if node_type == "gmail":
            return self.gmail(operation, config)
        if node_type == "google_drive":
            return self.drive(operation, config, artifacts)
        if node_type == "google_calendar":
            return self.calendar(operation, config)
        return self.docs(operation, config)

    def sheets(self, operation: str, config: dict) -> dict:
        url = SHEETS + "/" + segment(config["spreadsheet_id"])
        if operation == "list_tabs":
            data = self.http.json(
                "GET", url, params={"fields": "sheets(properties(sheetId,title,index,hidden))"}
            )
            return {"tabs": [sheet["properties"] for sheet in data.get("sheets", [])]}
        url += "/values/" + segment(config["range"])
        if operation == "read_range":
            return {"rows": self.http.json("GET", url).get("values", [])}
        append = operation == "append_rows"
        data = self.http.json(
            "POST" if append else "PUT",
            url + (":append" if append else ""),
            params={
                "valueInputOption": "RAW",
                **({"insertDataOption": "INSERT_ROWS"} if append else {}),
            },
            json={"values": config["rows"], "majorDimension": "ROWS"},
        )
        update = data["updates"] if append else data
        return {"updated_range": update["updatedRange"], "row_count": update["updatedRows"]}

    def gmail(self, operation: str, config: dict) -> dict:
        if operation == "search_messages":
            params = {"q": config["query"], "maxResults": 100}
            if config.get("cursor"):
                params["pageToken"] = config["cursor"]
            return listed(self.http.json("GET", GMAIL, params=params), "messages")
        if operation == "read_message":
            return {
                "message": self.http.json(
                    "GET", GMAIL + "/" + segment(config["message_id"]), params={"format": "full"}
                )
            }
        email = EmailMessage()
        email["To"] = ", ".join(config["to"])
        email["Subject"] = config["subject"]
        email.set_content(
            config["body"], subtype="html" if config.get("format") == "html" else "plain"
        )
        raw = base64.urlsafe_b64encode(email.as_bytes()).decode("ascii")
        data = self.http.json("POST", GMAIL + "/send", json={"raw": raw})
        return {"message_id": data["id"]}

    def drive(self, operation: str, config: dict, artifacts: ArtifactStore) -> dict:
        if operation == "list_files":
            query = drive_term(config["folder_id"]) + " in parents"
            return listed(self.drive_list(query, config.get("cursor")), "files")
        if operation == "download_file":
            url = DRIVE + "/" + segment(config["file_id"])
            metadata = self.http.json("GET", url, params={"fields": "id,name,mimeType"})
            media_type = metadata.get("mimeType", "")
            export = GOOGLE_EXPORT.get(media_type)
            if media_type.startswith("application/vnd.google-apps.") and not export:
                raise ProviderError(
                    "unsupported_file_type", "This Google Drive item cannot be downloaded."
                )
            data, content_type = self.http.file(
                url + "/export" if export else url,
                params={"mimeType": export} if export else {"alt": "media"},
            )
            return {
                "artifact_id": artifacts.put(
                    data, metadata.get("name", config["file_id"]), content_type
                )
            }
        data, media_type = artifacts.get(config["artifact_id"])
        boundary = uuid4().hex
        metadata = json.dumps(
            {"name": config["filename"], "parents": [config["folder_id"]]}
        ).encode()
        media_type = media_type.split(";", 1)[0].strip()
        if "\r" in media_type or "\n" in media_type:
            media_type = "application/octet-stream"
        prefix = (f"--{boundary}\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n").encode()
        part = (f"\r\n--{boundary}\r\nContent-Type: {media_type}\r\n\r\n").encode()
        payload = prefix + metadata + part + data + (f"\r\n--{boundary}--\r\n").encode()
        uploaded = self.http.json(
            "POST",
            DRIVE_UPLOAD,
            params={"uploadType": "multipart", "fields": "id"},
            headers={"Content-Type": f"multipart/related; boundary={boundary}"},
            content=payload,
        )
        return {"file_id": uploaded["id"]}

    def calendar(self, operation: str, config: dict) -> dict:
        params = {"pageToken": config["cursor"]} if config.get("cursor") else {}
        if operation == "list_calendars":
            data = self.http.json("GET", CALENDAR + "/users/me/calendarList", params=params)
            return {"calendars": data.get("items", []), "next_cursor": data.get("nextPageToken")}
        url = CALENDAR + "/calendars/" + segment(config["calendar_id"]) + "/events"
        if operation == "list_events":
            data = self.http.json(
                "GET", url, params={**params, "timeMin": config["from"], "timeMax": config["to"]}
            )
            return {"events": data.get("items", []), "next_cursor": data.get("nextPageToken")}
        data = self.http.json(
            "POST",
            url,
            json={
                "summary": config["title"],
                "start": {"dateTime": config["start_at"], "timeZone": config["timezone"]},
                "end": {"dateTime": config["end_at"], "timeZone": config["timezone"]},
            },
        )
        return {"event_id": data["id"]}

    def docs(self, operation: str, config: dict) -> dict:
        if operation == "create_document":
            return {
                "document_id": self.http.json("POST", DOCS, json={"title": config["title"]})[
                    "documentId"
                ]
            }
        document = config["document_id"]
        url = DOCS + "/" + segment(document)
        if operation == "read_document":
            return {"document": self.http.json("GET", url)}
        self.http.json(
            "POST",
            url + ":batchUpdate",
            json={
                "requests": [{"insertText": {"endOfSegmentLocation": {}, "text": config["text"]}}],
            },
        )
        return {"document_id": document}
