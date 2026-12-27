import base64
from urllib.parse import urlsplit

from flowcraft.connectors.http import ProviderError, ProviderHTTP, segment

SLACK = "https://slack.com/api/"
NOTION = "https://api.notion.com/v1/"
GITHUB = "https://api.github.com"
TRELLO = "https://api.trello.com/1"
EXTRA_KINDS = frozenset(
    {"slack", "notion", "github", "jira", "trello", "discord_webhook", "http", "smtp"}
)


def cursor_number(value, default):
    if value is None:
        return default
    if not value.isascii() or not value.isdecimal() or len(value) > 7:
        raise ProviderError("invalid_resource_cursor", "Reload the provider list for a new cursor.")
    return int(value)


class ExtraAdapter:
    def __init__(self, http: ProviderHTTP, kind: str, credentials: dict):
        self.http = http
        self.kind = kind
        self.credentials = credentials

    def notion(self, method, path, **kwargs):
        return self.http.json(
            method, NOTION + path, headers={"Notion-Version": "2025-09-03"}, **kwargs
        )

    def slack(self, method, path, **kwargs):
        data = self.http.json(method, SLACK + path, **kwargs)
        if not data.get("ok"):
            code = data.get("error")
            if code in {"invalid_auth", "token_revoked", "not_authed"}:
                raise ProviderError("connection_expired", "Reconnect the Slack bot.")
            if code in {"missing_scope", "not_in_channel", "channel_not_found"}:
                raise ProviderError(
                    "provider_permission_denied", "Check Slack scopes and channel membership."
                )
            raise ProviderError("provider_rejected", "Slack rejected this request.")
        return data

    def jira(self, method, path, **kwargs):
        identity = f"{self.credentials['email']}:{self.credentials['token']}".encode()
        headers = {"Authorization": "Basic " + base64.b64encode(identity).decode()}
        base = f"https://{self.credentials['site']}/rest/api/3"
        return self.http.json(method, base + path, headers=headers, authorized=False, **kwargs)

    def trello(self, method, path, **kwargs):
        params = {"key": self.credentials["api_key"], "token": self.credentials["token"]}
        response = self.http.request(
            method, TRELLO + path, params=params, authorized=False, **kwargs
        )
        try:
            return response.json()
        except ValueError as error:
            raise ProviderError(
                "provider_response_invalid",
                "Trello returned an unreadable result.",
                uncertain=self.http.writes,
            ) from error

    def test_connection(self) -> str:
        if self.kind == "slack":
            return self.slack("POST", "auth.test").get("team", "Slack bot")
        if self.kind == "notion":
            return self.notion("GET", "users/me").get("name", "Notion integration")
        if self.kind == "github":
            return self.http.json("GET", GITHUB + "/user").get("login", "GitHub account")
        if self.kind == "jira":
            return self.jira("GET", "/myself").get("displayName", "Jira account")
        if self.kind == "trello":
            return self.trello("GET", "/members/me").get("username", "Trello account")
        return self.http.json("GET", self.credentials["url"], authorized=False).get(
            "name", "Discord webhook"
        )

    def discover_resources(self, kind, config, cursor):
        if self.kind == "notion" and kind == "data_sources":
            payload = {"filter": {"property": "object", "value": "data_source"}}
            if cursor:
                payload["start_cursor"] = cursor
            data = self.notion("POST", "search", json=payload)
            items = [
                {
                    "id": row["id"],
                    "name": "".join(text.get("plain_text", "") for text in row.get("title", []))
                    or row["id"],
                }
                for row in data.get("results", [])
            ]
            return {"items": items, "next_cursor": data.get("next_cursor")}
        plans = {
            ("slack", "channels"): ("list_channels", "channels"),
            ("jira", "projects"): ("list_projects", "projects"),
            ("trello", "boards"): ("list_boards", "boards"),
            ("trello", "lists"): ("list_lists", "lists"),
        }
        instruction = plans.get((self.kind, kind))
        if instruction is None or (kind == "lists" and not config.get("board_id")):
            raise ProviderError(
                "resource_context_required", "Select an available parent resource first."
            )
        operation, field = instruction
        page = self.execute("", operation, {**config, "cursor": cursor}, None)
        rows = page[field]
        return {
            "items": [
                {
                    "id": str(item.get("key", item["id"]) if kind == "projects" else item["id"]),
                    "name": str(item.get("name") or item["id"]),
                }
                for item in rows
            ],
            "next_cursor": page.get("next_cursor"),
        }

    def execute(self, node_type, operation, config, artifacts):
        cursor = config.get("cursor")
        if self.kind == "slack":
            if operation == "list_channels":
                params = {"limit": 100, "types": "public_channel,private_channel"}
                if cursor:
                    params["cursor"] = cursor
                data = self.slack("GET", "conversations.list", params=params)
                return {
                    "channels": data.get("channels", []),
                    "next_cursor": data.get("response_metadata", {}).get("next_cursor") or None,
                }
            data = self.slack(
                "POST",
                "chat.postMessage",
                json={"channel": config["channel_id"], "text": config["text"]},
            )
            return {"message_id": data["ts"]}
        if self.kind == "notion":
            if operation == "get_page":
                return {"page": self.notion("GET", "pages/" + segment(config["page_id"]))}
            source = config["data_source_id"]
            if operation == "query_data_source":
                payload = {"page_size": 100}
                if cursor:
                    payload["start_cursor"] = cursor
                if config.get("filter") is not None:
                    payload["filter"] = config["filter"]
                data = self.notion(
                    "POST", "data_sources/" + segment(source) + "/query", json=payload
                )
                return {"records": data.get("results", []), "next_cursor": data.get("next_cursor")}
            data = self.notion(
                "POST",
                "pages",
                json={
                    "parent": {"type": "data_source_id", "data_source_id": source},
                    "properties": config["properties"],
                },
            )
            return {"page_id": data["id"]}
        if self.kind == "github":
            path = (
                GITHUB
                + "/repos/"
                + segment(config["owner"])
                + "/"
                + segment(config["repo"])
                + "/issues"
            )
            if operation == "list_issues":
                page = cursor_number(cursor, 1)
                response = self.http.request("GET", path, params={"per_page": 100, "page": page})
                rows = response.json()
                return {
                    "issues": [row for row in rows if "pull_request" not in row],
                    "next_cursor": str(page + 1)
                    if 'rel="next"' in response.headers.get("Link", "")
                    else None,
                }
            if operation == "create_issue":
                data = self.http.json(
                    "POST",
                    path,
                    json={
                        key: config[key] for key in ("title", "body") if config.get(key) is not None
                    },
                )
                return {"issue_number": data["number"]}
            return {
                "comment_id": self.http.json(
                    "POST",
                    path + "/" + str(config["issue_number"]) + "/comments",
                    json={"body": config["body"]},
                )["id"]
            }
        if self.kind == "jira":
            if operation == "list_projects":
                start = cursor_number(cursor, 0)
                data = self.jira(
                    "GET", "/project/search", params={"startAt": start, "maxResults": 50}
                )
                rows = data.get("values", [])
                return {
                    "projects": rows,
                    "next_cursor": str(start + len(rows))
                    if rows and not data.get("isLast", True)
                    else None,
                }
            if operation == "get_issue":
                return {"issue": self.jira("GET", "/issue/" + segment(config["issue_key"]))}
            fields = {
                "project": {"key": config["project_key"]},
                "issuetype": {"id": config["issue_type_id"]},
                "summary": config["summary"],
            }
            if config.get("description"):
                fields["description"] = {
                    "type": "doc",
                    "version": 1,
                    "content": [
                        {
                            "type": "paragraph",
                            "content": [{"type": "text", "text": config["description"]}],
                        },
                    ],
                }
            return {"issue_key": self.jira("POST", "/issue", json={"fields": fields})["key"]}
        if self.kind == "trello":
            if operation == "list_boards":
                return {"boards": self.trello("GET", "/members/me/boards")}
            if operation == "list_lists":
                return {
                    "lists": self.trello("GET", "/boards/" + segment(config["board_id"]) + "/lists")
                }
            if operation == "create_card":
                data = self.trello(
                    "POST",
                    "/cards",
                    json={
                        "idList": config["list_id"],
                        "name": config["name"],
                        "desc": config.get("description") or "",
                    },
                )
            else:
                data = self.trello(
                    "PUT",
                    "/cards/" + segment(config["card_id"]),
                    json={"idList": config["list_id"]},
                )
            return {"card_id": data["id"]}
        data = self.http.json(
            "POST",
            self.credentials["url"],
            authorized=False,
            params={"wait": "true"},
            json={"content": config["text"], "allowed_mentions": {"parse": []}},
        )
        return {"message_id": data["id"]}


def parse_discord_webhook(value: str) -> str:
    parsed = urlsplit(value)
    parts = parsed.path.strip("/").split("/")
    if (
        parsed.scheme != "https"
        or parsed.hostname != "discord.com"
        or parsed.username
        or parsed.password
        or parsed.port not in {None, 443}
        or parsed.query
        or parsed.fragment
        or len(parts) != 4
        or parts[:2] != ["api", "webhooks"]
        or not parts[2].isdigit()
        or not parts[3]
    ):
        raise ValueError("Enter a Discord webhook URL.")
    return value
