"""Portable development entry points for Compose and the test toolchain."""

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]


def run(*command: str, cwd: Path = ROOT) -> None:
    program = shutil.which(command[0])
    if program is None:
        raise SystemExit(f"Required command not found: {command[0]}")
    subprocess.run([program, *command[1:]], cwd=cwd, check=True)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=("start", "health", "test", "openapi"))
    args = parser.parse_args()
    if args.action == "start":
        subprocess.run([sys.executable, "scripts/bootstrap.py"], cwd=ROOT, check=True)
        run("docker", "compose", "up", "--build", "--detach", "--wait")
    elif args.action == "health":
        api = os.environ.get("API_PUBLIC_URL", "http://localhost:8000").rstrip("/")
        web = os.environ.get("WEB_ORIGIN", "http://localhost:5173")
        with urlopen(f"{api}/healthz", timeout=5) as response:
            if json.load(response) != {"status": "ok"}:
                raise SystemExit("Unexpected API health response.")
        with urlopen(web, timeout=5) as response:
            if response.status != 200:
                raise SystemExit("The web app is unavailable.")
        print("API and web app are healthy.")
    elif args.action == "test":
        run("uv", "run", "--locked", "ruff", "check", ".", cwd=ROOT / "backend")
        run("uv", "run", "--locked", "ruff", "format", "--check", ".", cwd=ROOT / "backend")
        run("uv", "run", "--locked", "pytest", cwd=ROOT / "backend")
        run("pnpm", "test")
    else:
        output = ROOT / "apps/web/src/generated/openapi.json"
        run(
            "uv",
            "run",
            "--locked",
            "flowcraft",
            "export-openapi",
            "--output",
            str(output),
            cwd=ROOT / "backend",
        )
        run("pnpm", "openapi:types")


if __name__ == "__main__":
    main()
