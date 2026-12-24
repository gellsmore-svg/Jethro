"""Put pinned supplier checkouts on the path. Jethro does not install them."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
DOMAINS = ROOT.parent
LOCK = ROOT / "suppliers.lock.json"

# A checkout is used only when its HEAD is the locked revision.
_CANDIDATES = {
    "deborah": ("JETHRO_DEBORAH", "/tmp/deborah-plan-control", DOMAINS / "Deborah"),
    "tirzah": ("JETHRO_TIRZAH", "/tmp/tirzah-json-capacity", DOMAINS / "Tirzah"),
    "keturah": ("JETHRO_KETURAH", "/tmp/keturah-origin-main", DOMAINS / "Keturah"),
}


def _revision(path: Path) -> str | None:
    try:
        return subprocess.check_output(
            ["git", "-C", str(path), "rev-parse", "HEAD"],
            text=True,
            stderr=subprocess.DEVNULL,
        ).strip()
    except (subprocess.CalledProcessError, FileNotFoundError, OSError):
        return None


def _pinned_sources() -> list[Path]:
    if not LOCK.is_file():
        return []
    data = json.loads(LOCK.read_text(encoding="utf-8"))
    found = []
    for name, spec in (data.get("suppliers") or {}).items():
        if spec.get("runtime") is False:
            continue
        wanted = spec.get("revision")
        for candidate in _CANDIDATES.get(name, ()):
            if isinstance(candidate, str) and candidate.startswith("JETHRO_"):
                raw = os.environ.get(candidate)
                path = Path(raw) if raw else None
            else:
                path = Path(candidate)
            if path is not None and path.is_dir() and _revision(path) == wanted:
                src = path / "src"
                if src.is_dir():
                    found.append(src)
                break
    return found


for src in reversed(_pinned_sources()):
    text = str(src)
    if text not in sys.path:
        sys.path.insert(0, text)


class Clock:
    def __init__(self) -> None:
        self.n = 0

    def __call__(self) -> str:
        self.n += 1
        return f"2026-12-24T00:00:00.{self.n:06d}+00:00"


@pytest.fixture
def engine():
    from jethro.engine import Engine
    from jethro.store import JsonStore

    return Engine(JsonStore(), clock=Clock())
