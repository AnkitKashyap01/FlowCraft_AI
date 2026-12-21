import re
from dataclasses import dataclass
from time import time
from typing import Literal

import httpx
from authlib.integrations.base_client.errors import OAuthError
from authlib.integrations.httpx_client import OAuth2Client

from flowcraft.api.errors import ApiError
from flowcraft.core.config import Settings

Provider = Literal["google", "microsoft"]
GOOGLE_SCOPE = "https://www.googleapis.com/auth/"
GOOGLE_SCOPES = {
    "sheets_read": GOOGLE_SCOPE + "spreadsheets.readonly",
    "sheets_write": GOOGLE_SCOPE + "spreadsheets",
    "drive_read": GOOGLE_SCOPE + "drive.readonly",
    "drive_write": GOOGLE_SCOPE + "drive",
    "calendar_read": GOOGLE_SCOPE + "calendar.readonly",
    "calendar_write": GOOGLE_SCOPE + "calendar",
    "docs_read": GOOGLE_SCOPE + "documents.readonly",
    "docs_write": GOOGLE_SCOPE + "documents",
    "gmail_read": GOOGLE_SCOPE + "gmail.readonly",
    "gmail_send": GOOGLE_SCOPE + "gmail.send",
    "profile": GOOGLE_SCOPE + "userinfo.email",
}
MS_SCOPES = {
    "profile": "User.Read",
    "mail_read": "Mail.Read",
    "mail_send": "Mail.Send",
    "files_read": "Files.Read",
    "files_write": "Files.ReadWrite",
    "teams_read": "Team.ReadBasic.All",
    "channels_read": "Channel.ReadBasic.All",
    "channels_send": "ChannelMessage.Send",
    "sites_read": "Sites.Read.All",
    "sites_write": "Sites.ReadWrite.All",
}

GOOGLE_REQUIRED = {
    "google_sheets": (
        ("sheets_read", "sheets_write", "drive_read", "drive_write"),
        ("sheets_write", "drive_write"),
    ),
    "gmail": (("gmail_read",), ("gmail_send",)),
    "google_drive": (("drive_read", "drive_write"), ("drive_write",)),
    "google_calendar": (("calendar_read", "calendar_write"), ("calendar_write",)),
    "google_docs": (
        ("docs_read", "docs_write", "drive_read", "drive_write"),
        ("docs_write", "drive_write"),
    ),
}
MS_REQUIRED = {
    "outlook": (("mail_read",), ("mail_send",)),
    "excel_online": (("files_read", "files_write"), ("files_write",)),
    "onedrive": (("files_read", "files_write"), ("files_write",)),
    "microsoft_teams": (("teams_read",), ("channels_send",)),
    "sharepoint": (("sites_read", "sites_write"), ("sites_write",)),
}


def scope_options(kind: str, node_type: str, operation: str, *, writes: bool) -> set[str]:
    if kind == "google":
        return {GOOGLE_SCOPES[key] for key in GOOGLE_REQUIRED[node_type][writes]}
    if operation == "list_channels" and node_type == "microsoft_teams":
        return {MS_SCOPES["channels_read"].casefold()}
    return {MS_SCOPES[key].casefold() for key in MS_REQUIRED[node_type][writes]}


def has_scope(
    kind: str, granted: list[str], node_type: str, operation: str, *, writes: bool
) -> bool:
    supported = scope_options(kind, node_type, operation, writes=writes)
    if kind == "microsoft":
        granted = [value.rsplit("/", 1)[-1].casefold() for value in granted]
    return bool(supported.intersection(granted))


@dataclass(frozen=True)
class OAuthConfig:
    client_id: str
    client_secret: str
    redirect_uri: str
    auth_url: str
    token_url: str
    scopes: list[str]
    extra: dict[str, str]

    def client(self) -> OAuth2Client:
        return OAuth2Client(
            self.client_id,
            self.client_secret,
            token_endpoint_auth_method="client_secret_post",
            redirect_uri=self.redirect_uri,
            scope=" ".join(self.scopes),
            code_challenge_method="S256",
            timeout=15,
            trust_env=False,
        )


def provider_config(settings: Settings, kind: Provider, *, read_only=False) -> OAuthConfig:
    if kind == "google":
        client, secret = settings.google_oauth_client_id, settings.google_oauth_client_secret
        scopes = [
            value
            for key, value in GOOGLE_SCOPES.items()
            if not read_only or not key.endswith(("_write", "_send"))
        ]
        scopes += ["openid"]
        auth_url = "https://accounts.google.com/o/oauth2/v2/auth"
        token_url = "https://oauth2.googleapis.com/token"
        extra = {"access_type": "offline", "prompt": "consent"}
    else:
        client, secret = settings.microsoft_oauth_client_id, settings.microsoft_oauth_client_secret
        tenant = settings.microsoft_oauth_tenant_id or "organizations"
        if not re.fullmatch(r"[A-Za-z0-9.-]+", tenant) or tenant in {".", ".."}:
            raise ApiError(503, "provider_needs_setup", "Configure a valid Microsoft OAuth tenant.")
        identity = f"https://login.microsoftonline.com/{tenant}/oauth2/v2.0"
        auth_url = identity + "/authorize"
        token_url = identity + "/token"
        scopes = [
            value
            for key, value in MS_SCOPES.items()
            if not read_only or not key.endswith(("_write", "_send"))
        ]
        scopes += ["offline_access"]
        extra = {"response_mode": "query"}
    if client is None or secret is None:
        raise ApiError(503, "provider_needs_setup", f"Configure {kind.title()} OAuth credentials.")
    return OAuthConfig(
        client,
        secret.get_secret_value(),
        settings.oauth_callback(kind),
        auth_url,
        token_url,
        scopes,
        extra,
    )


def token_payload(
    token: dict, *, fallback_scopes: list[str], previous_refresh: str | None = None
) -> dict:
    access = token.get("access_token")
    expires = token.get("expires_at")
    if not isinstance(access, str) or not access:
        raise ApiError(409, "oauth_response_invalid", "The provider did not issue an access token.")
    scope = token.get("scope")
    return {
        "access_token": access,
        "refresh_token": token.get("refresh_token") or previous_refresh,
        "expires_at": float(expires) if expires else time() + 3600,
        "scopes": scope.split() if isinstance(scope, str) and scope else fallback_scopes,
    }


def exchange_code(config: OAuthConfig, code: str, verifier: str) -> dict:
    try:
        with config.client() as client:
            token = client.fetch_token(config.token_url, code=code, code_verifier=verifier)
        return token_payload(token, fallback_scopes=config.scopes)
    except (OAuthError, httpx.HTTPError, ValueError) as error:
        raise ApiError(
            409, "oauth_exchange_failed", "Provider authorization could not be completed."
        ) from error


def refresh(config: OAuthConfig, credentials: dict) -> dict:
    refresh_token = credentials.get("refresh_token")
    if not refresh_token:
        raise ApiError(409, "connection_expired", "Reconnect the provider account.")
    try:
        with config.client() as client:
            client.scope = " ".join(credentials.get("scopes", []))
            token = client.refresh_token(config.token_url, refresh_token=refresh_token)
        return token_payload(
            token, fallback_scopes=credentials["scopes"], previous_refresh=refresh_token
        )
    except (OAuthError, httpx.HTTPError, ValueError) as error:
        raise ApiError(409, "connection_expired", "Reconnect the provider account.") from error
