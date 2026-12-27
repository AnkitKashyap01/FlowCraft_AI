from urllib.parse import urlsplit

import httpx

from flowcraft.artifacts.storage import ArtifactStore
from flowcraft.connectors.http import ProviderError, ProviderHTTP, segment

GRAPH = "https://graph.microsoft.com/v1.0"
DOWNLOAD_DOMAINS = (
    "sharepoint.com",
    "1drv.com",
    "onedrive.com",
    "storage.live.com",
    "blob.core.windows.net",
)


def trusted_download(url: str) -> bool:
    try:
        parsed = urlsplit(url)
        host = parsed.hostname or ""
        port = parsed.port
    except ValueError:
        return False
    return (
        parsed.scheme == "https"
        and port in {None, 443}
        and parsed.username is None
        and parsed.password is None
        and any(host == name or host.endswith("." + name) for name in DOWNLOAD_DOMAINS)
    )


def drive_item(drive_id: str, item_id: str) -> str:
    return "/drives/" + segment(drive_id) + "/items/" + segment(item_id)


class MicrosoftAdapter:
    def __init__(self, http: ProviderHTTP):
        self.http = http

    def test_connection(self) -> str:
        data = self.http.json(
            "GET", GRAPH + "/me", params={"$select": "displayName,userPrincipalName"}
        )
        return data.get("userPrincipalName") or data.get("displayName") or "Microsoft account"

    def page(self, path: str, config: dict, **params) -> tuple[list, str | None]:
        target = GRAPH + path
        cursor = config.get("cursor")
        if cursor:
            try:
                expected = httpx.URL(target)
                candidate = httpx.URL(cursor)
                valid = (
                    candidate.scheme == "https"
                    and candidate.host == expected.host
                    and candidate.port in {None, 443}
                    and not candidate.userinfo
                    and candidate.path == expected.path
                    and not candidate.fragment
                )
            except (httpx.InvalidURL, TypeError, ValueError):
                valid = False
            if not valid:
                raise ProviderError(
                    "invalid_resource_cursor", "Reload the resource list to get a new cursor."
                )
        response = self.http.json(
            "GET", cursor or target, params=None if cursor else (params or None)
        )
        return response.get("value", []), response.get("@odata.nextLink")

    def discover_resources(self, resource: str, config: dict, cursor: str | None) -> dict:
        settings = {**config, "cursor": cursor}
        if resource == "drives":
            records, next_cursor = self.page("/me/drives", settings)
        elif resource in {"folders", "workbooks"} and config.get("drive_id"):
            drive = "/drives/" + segment(config["drive_id"])
            path = (
                drive_item(config["drive_id"], config["folder_id"])
                if config.get("folder_id")
                else drive + "/root"
            )
            records, next_cursor = self.page(path + "/children", settings)
            if resource == "folders":
                records = [item for item in records if "folder" in item]
            else:
                records = [
                    item
                    for item in records
                    if item.get("name", "").casefold().endswith((".xlsx", ".xlsm"))
                ]
        elif resource == "folders":
            records, next_cursor = self.page("/me/mailFolders", settings)
        elif resource == "tables" and config.get("workbook_id") and config.get("drive_id"):
            path = drive_item(config["drive_id"], config["workbook_id"]) + "/workbook/tables"
            records, next_cursor = self.page(path, settings)
        elif resource == "teams":
            records, next_cursor = self.page("/me/joinedTeams", settings)
        elif resource == "channels" and config.get("team_id"):
            records, next_cursor = self.page(
                "/teams/" + segment(config["team_id"]) + "/channels", settings
            )
        elif resource == "sites":
            records, next_cursor = self.page("/sites", settings, search=config.get("query") or "*")
        elif resource == "lists" and config.get("site_id"):
            records, next_cursor = self.page(
                "/sites/" + segment(config["site_id"]) + "/lists", settings
            )
        else:
            raise ProviderError("resource_context_required", "Select the parent resource first.")
        return {
            "items": [
                {
                    "id": str(item["id"]),
                    "name": str(item.get("name") or item.get("displayName") or item["id"]),
                }
                for item in records
            ],
            "next_cursor": next_cursor,
        }

    def execute(
        self, node_type: str, operation: str, config: dict, artifacts: ArtifactStore
    ) -> dict:
        if node_type == "outlook":
            return self.outlook(operation, config)
        if node_type == "excel_online":
            return self.excel(operation, config)
        if node_type == "onedrive":
            return self.onedrive(operation, config, artifacts)
        if node_type == "microsoft_teams":
            return self.teams(operation, config)
        return self.sharepoint(operation, config)

    def outlook(self, operation: str, config: dict) -> dict:
        if operation == "list_messages":
            records, cursor = self.page(
                "/me/mailFolders/" + segment(config["folder_id"]) + "/messages", config
            )
            return {"messages": records, "next_cursor": cursor}
        if operation == "read_message":
            return {
                "message": self.http.json(
                    "GET", GRAPH + "/me/messages/" + segment(config["message_id"])
                )
            }
        self.http.request(
            "POST",
            GRAPH + "/me/sendMail",
            json={
                "message": {
                    "subject": config["subject"],
                    "body": {
                        "contentType": "HTML" if config.get("format") == "html" else "Text",
                        "content": config["body"],
                    },
                    "toRecipients": [
                        {"emailAddress": {"address": address}} for address in config["to"]
                    ],
                },
                "saveToSentItems": True,
            },
        )
        return {"accepted": True}

    def excel(self, operation: str, config: dict) -> dict:
        path = drive_item(config["drive_id"], config["workbook_id"]) + "/workbook/tables"
        if operation == "list_tables":
            tables, _ = self.page(path, config)
            return {"tables": tables}
        path += "/" + segment(config["table_id"]) + "/rows"
        if operation == "read_table_rows":
            records, cursor = self.page(path, config)
            return {
                "rows": [row for item in records for row in item["values"]],
                "next_cursor": cursor,
            }
        self.http.request("POST", GRAPH + path + "/add", json={"values": config["rows"]})
        return {"row_count": len(config["rows"])}

    def onedrive(self, operation: str, config: dict, artifacts: ArtifactStore) -> dict:
        drive_id = config["drive_id"]
        if operation == "list_items":
            records, cursor = self.page(
                drive_item(drive_id, config["folder_id"]) + "/children", config
            )
            return {"items": records, "next_cursor": cursor}
        if operation == "download_file":
            path = drive_item(drive_id, config["file_id"])
            metadata = self.http.json("GET", GRAPH + path, params={"$select": "name"})
            data, media_type = self.http.file(
                GRAPH + path + "/content", trusted_redirect=trusted_download
            )
            return {
                "artifact_id": artifacts.put(
                    data, metadata.get("name", config["file_id"]), media_type
                )
            }
        data, media_type = artifacts.get(config["artifact_id"])
        filename = config["filename"]
        if any(character in filename for character in '\\/:*?"<>|'):
            raise ProviderError("invalid_filename", "Choose a filename supported by OneDrive.")
        path = drive_item(drive_id, config["folder_id"]) + ":/" + segment(filename) + ":/content"
        response = self.http.json(
            "PUT", GRAPH + path, headers={"Content-Type": media_type}, content=data
        )
        return {"file_id": response["id"]}

    def teams(self, operation: str, config: dict) -> dict:
        if operation == "list_teams":
            records, cursor = self.page("/me/joinedTeams", config)
            return {"teams": records, "next_cursor": cursor}
        path = "/teams/" + segment(config["team_id"]) + "/channels"
        if operation == "list_channels":
            records, cursor = self.page(path, config)
            return {"channels": records, "next_cursor": cursor}
        url = GRAPH + path + "/" + segment(config["channel_id"]) + "/messages"
        response = self.http.json(
            "POST", url, json={"body": {"contentType": "text", "content": config["text"]}}
        )
        return {"message_id": response["id"]}

    def sharepoint(self, operation: str, config: dict) -> dict:
        if operation == "search_sites":
            records, cursor = self.page("/sites", config, search=config["query"])
            return {"sites": records, "next_cursor": cursor}
        path = "/sites/" + segment(config["site_id"]) + "/lists"
        if operation == "list_lists":
            records, cursor = self.page(path, config)
            return {"lists": records, "next_cursor": cursor}
        path += "/" + segment(config["list_id"]) + "/items"
        if operation == "list_items":
            records, cursor = self.page(path, config, **{"$expand": "fields"})
            return {"items": records, "next_cursor": cursor}
        result = self.http.json("POST", GRAPH + path, json={"fields": config["fields"]})
        return {"item_id": result["id"]}
