"""Initialize local configuration while preserving existing values."""

import os
import re
import secrets
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import quote

ROOT = Path(__file__).resolve().parents[1]
ASSIGNMENT = re.compile(r"^\s*(?:export\s+)?([A-Za-z_]\w*)\s*=\s*(.*?)\s*$")
EMPTY_VALUES = {"", '""', "''"}


def configured_value(raw: str) -> str:
    if raw.startswith(("'", '"')):
        delimiter = raw[0]
        return raw[1 : raw.rfind(delimiter)]
    return re.split(r"\s+#", raw, maxsplit=1)[0].strip()


def initialize(example: Path, destination: Path) -> None:
    original = destination.read_text("utf-8-sig") if destination.exists() else ""
    lines = original.splitlines()
    slots: dict[str, tuple[int, str]] = {}
    example_lines = example.read_text("utf-8").splitlines()
    for index, line in enumerate(lines):
        if match := ASSIGNMENT.match(line):
            slots[match[1]] = (index, match[2])

    for line in example_lines:
        if (match := ASSIGNMENT.match(line)) and match[1] not in slots:
            slots[match[1]] = (len(lines), match[2])
            lines.append(line)

    def fill(key: str, value: str) -> str:
        index, raw = slots[key]
        if raw not in EMPTY_VALUES and not raw.startswith("#"):
            return configured_value(raw)
        lines[index] = f"{key}={value}"
        return value

    password = fill("FLOWCRAFT_DB_PASSWORD", secrets.token_urlsafe(32))
    fill("TEMPORAL_DB_PASSWORD", secrets.token_urlsafe(32))
    fill("CONNECTION_ENCRYPTION_KEY", secrets.token_urlsafe(32) + "=")
    fill("CODE_RUNNER_TOKEN", secrets.token_urlsafe(32))
    fill(
        "DATABASE_URL",
        f"postgresql+psycopg://flowcraft:{quote(password, safe='')}@postgres:5432/flowcraft",
    )

    updated = "\n".join(lines) + "\n"
    if updated == original:
        return
    with NamedTemporaryFile(
        dir=destination.parent, delete=False, mode="w", encoding="utf-8"
    ) as temp:
        temp.write(updated)
    try:
        os.replace(temp.name, destination)
    finally:
        Path(temp.name).unlink(missing_ok=True)


if __name__ == "__main__":
    initialize(ROOT / ".env.example", ROOT / ".env")
    print("Local configuration is ready.")
