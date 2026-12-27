import base64
import ipaddress
import json
import re
import socket
from urllib.parse import urlencode, urljoin, urlsplit

import urllib3
from sqlalchemy import ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column

from flowcraft.ai.context import redact
from flowcraft.connectors.http import ProviderError
from flowcraft.db.models import Base

MAX_RESPONSE_BYTES = 512 * 1024
DOMAIN = re.compile(r"(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z0-9-]{2,63}")
HEADER = re.compile(r"[!#$%&'*+.^_`|~0-9A-Za-z-]+")
RESERVED_HEADERS = {
    "host",
    "authorization",
    "proxy-authorization",
    "cookie",
    "content-length",
    "transfer-encoding",
    "connection",
}


class HttpDestination(Base):
    __tablename__ = "http_destinations"

    workspace_id: Mapped[str] = mapped_column(
        ForeignKey("workspaces.id", ondelete="CASCADE"), primary_key=True
    )
    host: Mapped[str] = mapped_column(String(253), primary_key=True)


def host_name(value: str) -> str:
    host = value.strip().rstrip(".").encode("idna").decode("ascii").casefold()
    if not DOMAIN.fullmatch(host):
        raise ValueError("Enter a public domain name.")
    return host


def public_address(host: str, port: int) -> str:
    try:
        rows = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
        addresses = {ipaddress.ip_address(row[4][0]) for row in rows}
    except (socket.gaierror, ValueError) as error:
        raise ProviderError(
            "destination_unreachable", "The approved domain could not be resolved.", True
        ) from error
    if not addresses or any(not address.is_global for address in addresses):
        raise ProviderError(
            "destination_blocked", "The destination must resolve to public addresses."
        )
    return sorted(addresses, key=lambda address: (address.version, str(address)))[0].compressed


def checked_url(url: str, hosts: set[str], *, tls_only: bool):
    try:
        parsed = urlsplit(url)
        host = host_name(parsed.hostname or "")
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
    except (ValueError, UnicodeError) as error:
        raise ProviderError(
            "destination_blocked", "Enter a valid approved HTTP endpoint."
        ) from error
    if (
        parsed.scheme not in {"http", "https"}
        or (tls_only and parsed.scheme != "https")
        or parsed.username is not None
        or parsed.password is not None
        or parsed.fragment
        or host not in hosts
    ):
        raise ProviderError("destination_blocked", "Choose a workspace-approved destination.")
    return parsed, host, port


def send_pinned(method: str, parsed, host: str, port: int, headers: dict, payload: bytes | None):
    address = public_address(host, port)
    kwargs = {"port": port, "timeout": urllib3.Timeout(connect=4, read=8), "maxsize": 1}
    pool = (
        urllib3.HTTPSConnectionPool(address, **kwargs, assert_hostname=host, server_hostname=host)
        if parsed.scheme == "https"
        else urllib3.HTTPConnectionPool(address, **kwargs)
    )
    path = parsed.path or "/"
    if parsed.query:
        path += "?" + parsed.query
    authority = host if port in {80, 443} else f"{host}:{port}"
    try:
        response = pool.request(
            method,
            path,
            headers={**headers, "Host": authority},
            body=payload,
            redirect=False,
            retries=False,
            preload_content=False,
        )
        try:
            if response.status in {301, 302, 303, 307, 308}:
                return response.status, response.headers, b""
            data = response.read(MAX_RESPONSE_BYTES + 1, decode_content=True)
            if len(data) > MAX_RESPONSE_BYTES:
                raise ProviderError(
                    "http_response_too_large",
                    "The endpoint response exceeded the size limit.",
                    uncertain=method not in {"GET", "HEAD", "OPTIONS"},
                )
            return response.status, response.headers, data
        finally:
            response.close()
    except (urllib3.exceptions.HTTPError, OSError) as error:
        read = method in {"GET", "HEAD", "OPTIONS"}
        raise ProviderError(
            "http_request_failed", "The endpoint did not confirm the request.", read, not read
        ) from error
    finally:
        pool.close()


class HTTPAdapter:
    def __init__(self, credentials: dict, hosts: set[str]):
        self.credentials = credentials
        self.hosts = hosts

    def headers(self, mode):
        config = self.credentials
        if mode == "basic":
            pair = f"{config['username']}:{config['password']}".encode()
            return {"Authorization": "Basic " + base64.b64encode(pair).decode()}
        if mode == "bearer":
            return {"Authorization": "Bearer " + config["token"]}
        if mode == "api_key":
            return {config["header"]: config["api_key"]}
        if mode == "oauth2":
            parsed, host, port = checked_url(config["token_url"], self.hosts, tls_only=True)
            body = urlencode(
                {
                    "grant_type": "client_credentials",
                    "client_id": config["client_id"],
                    "client_secret": config["client_secret"],
                    **({"scope": config["scope"]} if config.get("scope") else {}),
                }
            ).encode()
            status, _, response = send_pinned(
                "POST",
                parsed,
                host,
                port,
                {"Content-Type": "application/x-www-form-urlencoded"},
                body,
            )
            if not 200 <= status < 300:
                raise ProviderError(
                    "oauth_token_failed", "The token endpoint did not grant access."
                )
            try:
                token = json.loads(response)["access_token"]
                return {"Authorization": "Bearer " + token}
            except (TypeError, KeyError, ValueError) as error:
                raise ProviderError(
                    "oauth_token_failed", "The token endpoint returned an unreadable token."
                ) from error
        return {}

    def test_connection(self) -> str:
        mode = self.credentials["auth"]
        if url := self.credentials.get("test_url"):
            response = self.execute(
                "http_request", "request", {"url": url, "method": "GET", "auth": mode}, None
            )
            if response["status_code"] >= 400:
                raise ProviderError(
                    "http_test_failed", "The configured test endpoint rejected the connection."
                )
        else:
            self.headers(mode)
        return f"HTTP {mode} credential"

    def execute(self, node_type, operation, config, artifacts):
        method, url, mode = config["method"], config["url"], config["auth"]
        parsed, host, port = checked_url(url, self.hosts, tls_only=mode != "none")
        if mode != "none" and self.credentials.get("auth") != mode:
            raise ProviderError(
                "connection_type_mismatch",
                "Select a credential for the configured authentication mode.",
            )
        headers = dict(config.get("headers") or {})
        if any(
            not HEADER.fullmatch(key)
            or key.casefold() in RESERVED_HEADERS
            or "\r" in val
            or "\n" in val
            for key, val in headers.items()
        ):
            raise ProviderError(
                "invalid_http_header",
                "Use the saved credential to configure authentication headers.",
            )
        auth_headers = self.headers(mode)
        if config.get("query"):
            query = urlencode(config["query"], doseq=True)
            parsed = parsed._replace(query="&".join(filter(None, (parsed.query, query))))
        payload = None if config.get("body") is None else json.dumps(config["body"]).encode()
        if payload is not None:
            headers.setdefault("Content-Type", "application/json")
        secret_values = (
            list(auth_headers.values())
            + [
                value.split(" ", 1)[1]
                for value in auth_headers.values()
                if value.startswith(("Bearer ", "Basic "))
            ]
            + [
                value
                for key, value in self.credentials.items()
                if key in {"token", "password", "api_key", "client_secret"}
            ]
        )
        for _ in range(5):
            status, result_headers, body = send_pinned(
                method, parsed, host, port, {**headers, **auth_headers}, payload
            )
            if status not in {301, 302, 303, 307, 308}:
                break
            location = result_headers.get("Location")
            if not location:
                raise ProviderError(
                    "invalid_http_redirect", "The endpoint returned an invalid redirect."
                )
            destination = (parsed.scheme, host, port)
            parsed, host, port = checked_url(
                urljoin(parsed.geturl(), location), self.hosts, tls_only=bool(auth_headers)
            )
            if destination != (parsed.scheme, host, port):
                auth_headers, headers = {}, {}
            if status == 303 or (status in {301, 302} and method == "POST"):
                method, payload = "GET", None
        else:
            raise ProviderError("http_redirect_limit", "The endpoint exceeded the redirect limit.")
        if (status == 408 or status >= 500) and config["method"] not in {"GET", "HEAD", "OPTIONS"}:
            raise ProviderError(
                "http_write_needs_review",
                "The endpoint could not confirm the write.",
                uncertain=True,
            )
        text = body.decode("utf-8", errors="replace")
        for secret in secret_values:
            if secret:
                text = text.replace(secret, "[redacted]")
        try:
            result = json.loads(text) if text else None
        except ValueError:
            result = text
        if isinstance(result, dict) and config.get("response_fields"):
            result = {key: result[key] for key in config["response_fields"] if key in result}
        return {"status_code": status, "body": redact(result)}
