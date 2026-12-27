from pathlib import Path
from runpy import run_path
from urllib.parse import urlsplit


def test_bootstrap_preserves_local_values_and_is_idempotent(tmp_path):
    root = Path(__file__).resolve().parents[3]
    initialize = run_path(str(root / "scripts/bootstrap.py"))["initialize"]
    env = tmp_path / ".env"
    env.write_text(
        "# Existing settings\nFLOWCRAFT_DB_PASSWORD='a:@/#'\n"
        "LLM_MODEL=local-model\nEXTRA_SETTING=preserved\n",
        encoding="utf-8",
    )
    initialize(root / ".env.example", env)
    contents = env.read_text("utf-8")
    assert "FLOWCRAFT_DB_PASSWORD='a:@/#'" in contents
    assert "LLM_MODEL=local-model" in contents
    assert "EXTRA_SETTING=preserved" in contents
    url = next(
        line.split("=", 1)[1] for line in contents.splitlines() if line.startswith("DATABASE_URL=")
    )
    assert urlsplit(url).password == "a%3A%40%2F%23"
    initialize(root / ".env.example", env)
    assert env.read_text("utf-8") == contents
