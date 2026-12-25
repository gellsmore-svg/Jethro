"""Fetch the exact supplier revisions in suppliers.lock.json into .deps/.

    python scripts/suppliers.py

The tests use these checkouts. Nothing is installed, and a checkout that is
already at its revision is left alone.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def git(*args: str) -> str:
    return subprocess.run(["git", *args], check=True, capture_output=True, text=True).stdout.strip()


def main() -> None:
    suppliers = json.loads((ROOT / "suppliers.lock.json").read_text(encoding="utf-8"))["suppliers"]
    for name, spec in suppliers.items():
        path, wanted = ROOT / ".deps" / name, spec["revision"]
        if not (path / ".git").exists():
            path.mkdir(parents=True, exist_ok=True)
            git("-C", str(path), "init", "-q")
            git("-C", str(path), "remote", "add", "origin", spec["repository"])
        held = subprocess.run(["git", "-C", str(path), "rev-parse", "-q", "--verify", "HEAD"],
                              capture_output=True, text=True).stdout.strip()
        if held != wanted:
            git("-C", str(path), "fetch", "-q", "--depth", "1", "origin", wanted)
            git("-C", str(path), "checkout", "-q", "--detach", wanted)
        print(f"{name} {wanted}")


if __name__ == "__main__":
    main()
