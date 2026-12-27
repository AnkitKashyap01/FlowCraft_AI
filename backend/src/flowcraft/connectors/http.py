from collections.abc import Callable
from dataclasses import dataclass
from urllib.parse import quote

import httpx

from flowcraft.artifacts.storage import MAX_FILE_BYTES


@dataclass
class ProviderError(Exception):
    code: str
    message: str
    retryable: bool = False
    uncertain: bool = False

    def payload(self) -> dict:
        return {"code": self.code, "message": self.message, "retryable": self.retryable}


def segment(value: str) -> str:
    if not value or value in {".", ".."}:
        raise ProviderError("invalid_resource", "Choose a valid provider resource.")
    return quote(value, safe="")


class ProviderHTTP:
    def __init__(self, client: httpx.Client, access_token: str, *, writes: bool = False):
        self.client = client
        self.token = access_token
        self.writes = writes

    def verify(self, response: httpx.Response) -> None:
        status = response.status_code
        if 200 <= status < 300:
            return
        if status == 401:
            raise ProviderError("connection_expired", "Reconnect the provider account.")
        if status == 403:
            raise ProviderError(
                "provider_permission_denied", "Check the account's access and consent."
            )
        if status == 404:
            raise ProviderError("resource_not_found", "Select an accessible provider resource.")
        if status == 429:
            raise ProviderError(
                "provider_throttled", "The provider is throttling requests.", retryable=True
            )
        if status >= 500 or status == 408:
            raise ProviderError(
                "provider_unavailable",
                "The provider could not confirm the operation.",
                retryable=not self.writes,
                uncertain=self.writes,
            )
        raise ProviderError("provider_rejected", "The provider rejected the submitted settings.")

    def request(
        self,
        method: str,
        url: str,
        *,
        authorized: bool = True,
        redirect_ok: bool = False,
        **kwargs,
    ) -> httpx.Response:
        headers = dict(kwargs.pop("headers", {}))
        if authorized:
            headers["Authorization"] = "Bearer " + self.token
        try:
            response = self.client.request(
                method, url, headers=headers, follow_redirects=False, **kwargs
            )
        except httpx.TransportError as error:
            raise ProviderError(
                "provider_connection_failed",
                "The provider did not confirm the request.",
                retryable=not self.writes,
                uncertain=self.writes,
            ) from error
        if redirect_ok and response.status_code in {301, 302, 303, 307, 308}:
            return response
        self.verify(response)
        return response

    def json(self, method: str, url: str, **kwargs) -> dict:
        response = self.request(method, url, **kwargs)
        if not response.content:
            return {}
        try:
            data = response.json()
        except ValueError as error:
            raise ProviderError(
                "provider_response_invalid",
                "The provider returned an unreadable result.",
                uncertain=self.writes,
            ) from error
        if not isinstance(data, dict):
            raise ProviderError(
                "provider_response_invalid",
                "The provider returned an unexpected result.",
                uncertain=self.writes,
            )
        return data

    def file(
        self,
        url: str,
        *,
        authorized: bool = True,
        params: dict | None = None,
        trusted_redirect: Callable[[str], bool] | None = None,
    ) -> tuple[bytes, str]:
        headers = {"Authorization": "Bearer " + self.token} if authorized else {}
        try:
            with self.client.stream(
                "GET", url, follow_redirects=False, headers=headers, params=params
            ) as response:
                if response.is_redirect and trusted_redirect:
                    destination = response.headers.get("location", "")
                    if not trusted_redirect(destination):
                        raise ProviderError(
                            "provider_redirect_rejected",
                            "The provider returned an unrecognized download location.",
                        )
                    return self.file(destination, authorized=False)
                self.verify(response)
                data = bytearray()
                for chunk in response.iter_bytes():
                    if len(data) + len(chunk) > MAX_FILE_BYTES:
                        raise ProviderError("artifact_too_large", "Files are limited to 10 MiB.")
                    data.extend(chunk)
                return bytes(data), response.headers.get("content-type", "application/octet-stream")
        except httpx.TransportError as error:
            raise ProviderError(
                "provider_connection_failed", "The file could not be retrieved.", True
            ) from error
