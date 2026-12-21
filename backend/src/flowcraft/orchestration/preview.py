import re

SENSITIVE_FIELD = re.compile(
    r"password|passphrase|secret|token|authorization|cookie|api[_-]?key|credential", re.IGNORECASE
)


def preview(value, depth=0):
    if depth >= 6:
        return "[truncated]"
    if isinstance(value, dict):
        return {
            key: "[redacted]" if SENSITIVE_FIELD.search(key) else preview(item, depth + 1)
            for key, item in list(value.items())[:50]
        }
    if isinstance(value, list):
        return [preview(item, depth + 1) for item in value[:50]]
    if isinstance(value, str):
        return value if len(value) <= 1000 else value[:1000] + "…"
    return value
