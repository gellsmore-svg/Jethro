"""Local persistence.

The standalone store keeps one workspace in memory and appends each committed
change to a journal. A save carries the revision it read. A second writer that
still holds the older revision is refused, so one update does not silently
replace another. A torn final line is not a commit: the next open ignores it
and the following save continues from the last complete revision.

This store does not require Tirzah. It is one JSON journal, not a second
semantic database.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Callable

from jethro.errors import JethroError
from jethro.model import SCHEMA, empty_workspace, migrate_workspace

JOURNAL_SCHEMA = "jethro.journal.v1"
COLLECTIONS = tuple(key for key, value in empty_workspace().items() if isinstance(value, dict))


def plain_copy(value: Any) -> Any:
    """A JSON-shaped copy that does not share lists or records with the store."""
    if isinstance(value, dict):
        return {key: plain_copy(item) for key, item in value.items()}
    if isinstance(value, list):
        return [plain_copy(item) for item in value]
    return value


def _dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


class _Node(dict):
    """A record that reports in-place edits to the store."""

    def __init__(self, data: dict, note: Callable[[], None]):
        super().__init__()
        self._note = note
        for key, item in data.items():
            super().__setitem__(key, _coerce(item, note))

    def __setitem__(self, key, value) -> None:
        super().__setitem__(key, _coerce(value, self._note))
        self._note()

    def __delitem__(self, key) -> None:
        super().__delitem__(key)
        self._note()

    def update(self, other=(), **kwargs) -> None:
        pairs = list(other.items()) if isinstance(other, dict) else list(other)
        pairs.extend(kwargs.items())
        for key, value in pairs:
            self[key] = value


class _Bag(list):
    """A list that reports appends separately from later edits of its items."""

    def __init__(self, items: list, note: Callable[[str], None], item_note: Callable[[], None] | None = None):
        super().__init__()
        self._note = note
        self._item_note = item_note or (lambda: note("mutate"))
        for item in items:
            super().append(_coerce(item, self._item_note))

    def append(self, item) -> None:
        super().append(_coerce(item, self._item_note))
        self._note("append")

    def extend(self, items) -> None:
        for item in items:
            self.append(item)

    def __setitem__(self, index, value) -> None:
        super().__setitem__(index, _coerce(value, self._item_note))
        self._note("mutate")

    def __delitem__(self, index) -> None:
        super().__delitem__(index)
        self._note("mutate")

    def insert(self, index, item) -> None:
        super().insert(index, _coerce(item, self._item_note))
        self._note("mutate")

    def pop(self, index=-1):
        value = super().pop(index)
        self._note("mutate")
        return value

    def clear(self) -> None:
        super().clear()
        self._note("mutate")


class _Coll(dict):
    """One collection. Inserts and deletes are recorded by id."""

    def __init__(self, items: dict, store: "JsonStore", name: str):
        super().__init__()
        self._store = store
        self._name = name
        for key, value in items.items():
            super().__setitem__(key, _coerce(value, lambda key=key: store._touch(name, key)))

    def __setitem__(self, key, value) -> None:
        note = lambda key=key: self._store._touch(self._name, key)
        super().__setitem__(key, _coerce(value, note))
        note()

    def __delitem__(self, key) -> None:
        super().__delitem__(key)
        self._store._delete(self._name, key)


def _coerce(value: Any, note: Callable[[], None]) -> Any:
    if isinstance(value, _Node):
        return value if value._note is note else _Node(value, note)
    if isinstance(value, dict):
        return _Node(value, note)
    if isinstance(value, _Bag):
        return value
    if isinstance(value, list):
        return _Bag(value, lambda mode: note(), note)
    return value


class JsonStore:
    def __init__(self, path: str | Path | None = None):
        self.path = Path(path) if path is not None else None
        self._canonical: dict[str, Any] | None = None
        self._sig: tuple[int, int] | None = None
        self._format = "memory"
        self._dirty: dict[str, set[str]] = {name: set() for name in COLLECTIONS}
        self._deleted: dict[str, set[str]] = {name: set() for name in COLLECTIONS}
        self._events_index = 0
        self._events_touched = False
        self._events_replaced = False
        if self.path is None:
            self._canonical = self._wrap(empty_workspace())

    def load(self) -> dict[str, Any]:
        """Return a detached copy. Editing it does not change the store."""
        self._ensure_loaded()
        return plain_copy(self._canonical)

    def borrow(self) -> dict[str, Any]:
        """Return the live workspace. The engine mutates this and then saves it."""
        self._ensure_loaded()
        assert self._canonical is not None
        return self._canonical

    def export(self) -> dict[str, Any]:
        """A plain copy of the committed workspace, for one atomic batch."""
        return self.load()

    def save(self, workspace: dict[str, Any]) -> None:
        if workspace.get("schema") not in {SCHEMA, "jethro.workspace.v1"}:
            raise ValueError(f"unsupported workspace schema: {workspace.get('schema')!r}")
        if self.path is None:
            self._save_unlocked(workspace)
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        import fcntl

        lock_path = self.path.with_name(self.path.name + ".lock")
        with lock_path.open("a+b") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            self._save_unlocked(workspace)

    def _save_unlocked(self, workspace: dict[str, Any]) -> None:
        self._ensure_loaded()
        assert self._canonical is not None
        current = self._committed_revision()
        expected = workspace.get("revision", 0)
        if expected != current:
            raise JethroError(
                "store.conflict",
                f"the workspace revision is {current}; this save was based on {expected}",
            )
        if workspace is self._canonical:
            patch = self._dirty_patch()
            revision = current + 1
            workspace["revision"] = revision
            self._clear_tracking()
        else:
            incoming = migrate_workspace(plain_copy(workspace))
            patch = self._structural_patch(plain_copy(self._canonical), incoming)
            revision = current + 1
            incoming["revision"] = revision
            incoming["schema"] = SCHEMA
            self._canonical = self._wrap(incoming)
        self._publish(patch, revision)

    def _touch(self, collection: str, record_id: str) -> None:
        self._dirty[collection].add(record_id)
        self._deleted[collection].discard(record_id)

    def _delete(self, collection: str, record_id: str) -> None:
        self._deleted[collection].add(record_id)
        self._dirty[collection].discard(record_id)

    def _touch_events(self, mode: str) -> None:
        self._events_touched = True
        if mode == "mutate":
            self._events_replaced = True

    def _clear_tracking(self) -> None:
        for name in COLLECTIONS:
            self._dirty[name].clear()
            self._deleted[name].clear()
        self._events_index = len(self._canonical["events"]) if self._canonical else 0
        self._events_touched = False
        self._events_replaced = False

    def _dirty_patch(self) -> dict[str, Any]:
        assert self._canonical is not None
        upserts: dict[str, dict] = {}
        deletes: dict[str, list[str]] = {}
        for name in COLLECTIONS:
            changed = {}
            for record_id in sorted(self._dirty[name]):
                record = self._canonical[name].get(record_id)
                if record is not None:
                    changed[record_id] = plain_copy(record)
            if changed:
                upserts[name] = changed
            removed = sorted(self._deleted[name])
            if removed:
                deletes[name] = removed
        patch: dict[str, Any] = {}
        if upserts:
            patch["upserts"] = upserts
        if deletes:
            patch["deletes"] = deletes
        events = self._canonical["events"]
        if self._events_replaced:
            patch["events"] = plain_copy(list(events))
        elif self._events_touched:
            patch["events_append"] = plain_copy(list(events[self._events_index:]))
        return patch

    def _structural_patch(self, before: dict[str, Any], after: dict[str, Any]) -> dict[str, Any]:
        upserts: dict[str, dict] = {}
        deletes: dict[str, list[str]] = {}
        for name in COLLECTIONS:
            old = before.get(name) or {}
            new = after.get(name) or {}
            changed = {key: value for key, value in new.items() if old.get(key) != value}
            removed = sorted(key for key in old if key not in new)
            if changed:
                upserts[name] = changed
            if removed:
                deletes[name] = removed
        patch: dict[str, Any] = {}
        if upserts:
            patch["upserts"] = upserts
        if deletes:
            patch["deletes"] = deletes
        old_events = list(before.get("events") or [])
        new_events = list(after.get("events") or [])
        if new_events != old_events:
            if new_events[: len(old_events)] == old_events:
                patch["events_append"] = new_events[len(old_events):]
            else:
                patch["events"] = new_events
        return patch

    def _publish(self, patch: dict[str, Any], revision: int) -> None:
        if self.path is None:
            return
        line = {"revision": revision, **patch}
        payload = (_dumps(line) + "\n").encode("utf-8")
        if self._format != "journal":
            body = (_dumps({"schema": JOURNAL_SCHEMA}) + "\n").encode("utf-8") + payload
            temporary = self.path.with_suffix(self.path.suffix + ".tmp")
            temporary.write_bytes(body)
            os.replace(temporary, self.path)
            self._format = "journal"
        else:
            self._strip_torn_tail()
            with self.path.open("ab") as handle:
                handle.write(payload)
                handle.flush()
                os.fsync(handle.fileno())
        self._sig = self._stat()

    def _strip_torn_tail(self) -> None:
        assert self.path is not None
        if not self.path.is_file():
            return
        data = self.path.read_bytes()
        if not data or data.endswith(b"\n"):
            return
        cut = data.rfind(b"\n")
        self.path.write_bytes(data[: cut + 1] if cut >= 0 else b"")

    def _ensure_loaded(self) -> None:
        if self.path is None:
            if self._canonical is None:
                self._canonical = self._wrap(empty_workspace())
            return
        sig = self._stat()
        if self._canonical is not None and sig == self._sig:
            return
        loaded, journal_format = self._read_disk()
        self._canonical = self._wrap(loaded)
        self._format = journal_format
        self._sig = sig

    def _committed_revision(self) -> int:
        """Revision of the last committed workspace, not of an unsaved edit."""
        if self.path is not None:
            sig = self._stat()
            if sig != self._sig:
                loaded, journal_format = self._read_disk()
                # Another writer committed. Drop any uncommitted local edit.
                self._canonical = self._wrap(loaded)
                self._format = journal_format
                self._sig = sig
        assert self._canonical is not None
        return int(self._canonical.get("revision", 0))

    def _stat(self) -> tuple[int, int] | None:
        if self.path is None or not self.path.is_file():
            return None
        stat = self.path.stat()
        return (stat.st_mtime_ns, stat.st_size)

    def _read_disk(self) -> tuple[dict[str, Any], str]:
        assert self.path is not None
        if not self.path.is_file() or self.path.stat().st_size == 0:
            return empty_workspace(), "absent"
        raw = self.path.read_bytes()
        if not raw.endswith(b"\n"):
            cut = raw.rfind(b"\n")
            raw = raw[: cut + 1] if cut >= 0 else b""
        text = raw.decode("utf-8")
        if not text.strip():
            return empty_workspace(), "absent"
        first = text.splitlines()[0]
        try:
            header = json.loads(first)
        except json.JSONDecodeError as exc:
            raise ValueError(f"unsupported workspace schema: {first!r}") from exc
        if isinstance(header, dict) and header.get("schema") == JOURNAL_SCHEMA:
            workspace = empty_workspace()
            for index, line in enumerate(text.splitlines()[1:], start=2):
                if not line.strip():
                    continue
                try:
                    patch = json.loads(line)
                except json.JSONDecodeError as exc:
                    raise ValueError(f"torn or corrupt journal at line {index}") from exc
                _apply_patch(workspace, patch)
            return migrate_workspace(workspace), "journal"
        try:
            data = json.loads(text)
        except json.JSONDecodeError as exc:
            raise ValueError("workspace file is not a Jethro journal or snapshot") from exc
        if not isinstance(data, dict) or data.get("schema") not in {SCHEMA, "jethro.workspace.v1"}:
            raise ValueError(f"unsupported workspace schema: {data.get('schema')!r}" if isinstance(data, dict) else "unsupported workspace schema")
        return migrate_workspace(data), "legacy"

    def _wrap(self, data: dict[str, Any]) -> dict[str, Any]:
        migrated = migrate_workspace(plain_copy(data))
        wrapped: dict[str, Any] = {
            "schema": SCHEMA,
            "revision": int(migrated.get("revision", 0)),
        }
        for name in COLLECTIONS:
            wrapped[name] = _Coll(migrated.get(name) or {}, self, name)
        wrapped["events"] = _Bag(
            list(migrated.get("events") or []),
            self._touch_events,
            lambda: self._touch_events("mutate"),
        )
        self._events_index = len(wrapped["events"])
        self._events_touched = False
        self._events_replaced = False
        for name in COLLECTIONS:
            self._dirty[name].clear()
            self._deleted[name].clear()
        return wrapped


def _apply_patch(workspace: dict[str, Any], patch: dict[str, Any]) -> None:
    for name, records in (patch.get("upserts") or {}).items():
        if name not in COLLECTIONS or not isinstance(records, dict):
            continue
        bucket = workspace.setdefault(name, {})
        for record_id, record in records.items():
            bucket[record_id] = record
    for name, identifiers in (patch.get("deletes") or {}).items():
        if name not in COLLECTIONS:
            continue
        bucket = workspace.setdefault(name, {})
        for record_id in identifiers or []:
            bucket.pop(record_id, None)
    if isinstance(patch.get("events"), list):
        workspace["events"] = list(patch["events"])
    elif isinstance(patch.get("events_append"), list):
        workspace.setdefault("events", []).extend(patch["events_append"])
    if "revision" in patch:
        workspace["revision"] = patch["revision"]
