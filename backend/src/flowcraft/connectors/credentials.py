import re

from pydantic import EmailStr, TypeAdapter, ValidationError

from flowcraft.api.errors import ApiError
from flowcraft.connectors.destinations import HEADER, RESERVED_HEADERS, host_name
from flowcraft.connectors.extra import parse_discord_webhook

REQUIRED = {
    "slack": {"token"},
    "notion": {"token"},
    "github": {"token"},
    "jira": {"site", "email", "token"},
    "trello": {"api_key", "token"},
    "discord_webhook": {"url"},
    "smtp": {"host", "port", "username", "password", "from_address"},
}
HTTP_FIELDS = {
    "basic": {"username", "password"},
    "bearer": {"token"},
    "api_key": {"header", "api_key"},
    "oauth2": {"token_url", "client_id", "client_secret"},
}
EMAIL = TypeAdapter(EmailStr)


def validated_credentials(kind: str, raw: dict) -> dict:
    values = {
        key: value.get_secret_value() for key, value in raw.items() if value.get_secret_value()
    }
    required = REQUIRED.get(kind, set())
    optional = set()
    if kind == "http":
        mode = values.get("auth")
        if mode not in HTTP_FIELDS:
            raise ApiError(422, "invalid_credentials", "Choose an HTTP authentication mode.")
        required = HTTP_FIELDS[mode] | {"auth"}
        optional = {"scope", "test_url"}
    if not required <= values.keys() or values.keys() - (required | optional):
        raise ApiError(
            422, "invalid_credentials", "Complete the credential fields for this provider."
        )
    try:
        if kind == "jira":
            values["site"] = host_name(values["site"])
            if not values["site"].endswith(".atlassian.net"):
                raise ValueError("Choose the Atlassian Cloud site domain.")
            EMAIL.validate_python(values["email"])
        if kind == "discord_webhook":
            values["url"] = parse_discord_webhook(values["url"])
        if kind == "smtp":
            values["host"] = host_name(values["host"])
            EMAIL.validate_python(values["from_address"])
            if values["port"] not in {"465", "587"}:
                raise ValueError("Choose the SMTP TLS port 465 or 587.")
        if kind == "http" and values["auth"] == "api_key":
            name = values["header"]
            if not HEADER.fullmatch(name) or name.casefold() in RESERVED_HEADERS:
                raise ValueError("Choose a dedicated API key header.")
        for key in ("token", "api_key"):
            if key in values and re.search(r"[\r\n]", values[key]):
                raise ValueError("Use one line for the credential.")
    except (ValueError, UnicodeError, ValidationError) as error:
        raise ApiError(
            422, "invalid_credentials", "Review the provider address and credential fields."
        ) from error
    return values
