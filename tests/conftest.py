"""Put sibling checkouts on the path. Jethro does not install them."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
DOMAINS = ROOT.parent
for name in ("Deborah", "Tirzah", "Keturah"):
    src = DOMAINS / name / "src"
    if src.is_dir() and str(src) not in sys.path:
        sys.path.insert(0, str(src))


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
