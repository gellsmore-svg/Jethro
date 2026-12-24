"""The imported suppliers are the locked revisions, or the test fails."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

pytestmark = pytest.mark.integration

ROOT = Path(__file__).resolve().parents[1]


def _head(module_file: str) -> str:
    path = Path(module_file).resolve()
    for parent in [path, *path.parents]:
        if (parent / ".git").exists():
            return subprocess.check_output(
                ["git", "-C", str(parent), "rev-parse", "HEAD"],
                text=True,
            ).strip()
    raise AssertionError(f"no git checkout contains {module_file}")


def test_imported_suppliers_match_the_lock():
    lock = json.loads((ROOT / "suppliers.lock.json").read_text(encoding="utf-8"))
    suppliers = lock["suppliers"]
    import deborah
    import keturah
    import tirzah

    assert _head(deborah.__file__) == suppliers["deborah"]["revision"]
    assert _head(tirzah.__file__) == suppliers["tirzah"]["revision"]
    assert _head(keturah.__file__) == suppliers["keturah"]["revision"]
    assert suppliers["scl"]["runtime"] is False
