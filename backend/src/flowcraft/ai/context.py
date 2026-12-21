import json

from flowcraft.api.errors import ApiError
from flowcraft.orchestration.preview import SENSITIVE_FIELD


def redact(value):
    if isinstance(value, dict):
        return {
            key: "[redacted]" if SENSITIVE_FIELD.search(key) else redact(item)
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [redact(item) for item in value]
    return value


def bounded_context(value: dict) -> dict:
    if len(json.dumps(value, ensure_ascii=False).encode()) > 256 * 1024:
        raise ApiError(
            422, "agent_context_too_large", "Filter the data before passing it to the agent."
        )
    return value
