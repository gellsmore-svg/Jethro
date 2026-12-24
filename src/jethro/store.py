"""Local persistence. One JSON document, replaced atomically.

This is the standalone store. It does not require Tirzah. A Tirzah-backed
store speaks the same load/save pair; see tirzah_store.py.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from jethro.model import SCHEMA, empty_workspace


class JsonStore:
    def __init__(self, path: str | Path | None = None):
        self.path = Path(path) if path is not None else None
        self._memory: dict[str, Any] | None = None if path is not None else empty_workspace()

    def load(self) -> dict[str, Any]:
        if self.path is None:
            assert self._memory is not None
            return json.loads(json.dumps(self._memory))
        if not self.path.is_file():
            return empty_workspace()
        data = json.loads(self.path.read_text(encoding="utf-8"))
        if data.get("schema") != SCHEMA:
            raise ValueError(f"unsupported workspace schema: {data.get('schema')!r}")
        return data

    def save(self, workspace: dict[str, Any]) -> None:
        if workspace.get("schema") != SCHEMA:
            raise ValueError(f"unsupported workspace schema: {workspace.get('schema')!r}")
        if self.path is None:
            self._memory = json.loads(json.dumps(workspace))
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(workspace, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
        temporary = self.path.with_suffix(self.path.suffix + ".tmp")
        temporary.write_text(payload, encoding="utf-8")
        os.replace(temporary, self.path)
