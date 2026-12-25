"""Local persistence, and the change tracking every Jethro store shares.

``TrackedStore`` holds one live workspace and notes the first change to each
record, so a save carries only what changed and a failed operation can be put
back exactly. A subclass decides where the change is published.

``JsonStore`` is the standalone store. It appends each committed change to a
journal. A save carries the revision it read, and a second writer that still
holds the older revision is refused. A torn final line is not a commit. This
store does not require Tirzah. It is one JSON journal, not a second semantic
database.
"""

from __future__ import annotations

import json
import os
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Callable, Iterator

from jethro.errors import JethroError
from jethro.model import ACCEPTED_SCHEMAS, SCHEMA, empty_workspace, migrate_workspace

JOURNAL_SCHEMA = "jethro.journal.v2"
PREVIOUS_JOURNAL_SCHEMA = "jethro.journal.v1"
COLLECTIONS = tuple(key for key, value in empty_workspace().items() if isinstance(value, dict))
_ABSENT = object()


def plain_copy(value: Any) -> Any:
    """A JSON-shaped copy that does not share lists or records with the store."""
    if isinstance(value, dict):
        return {key: plain_copy(item) for key, item in value.items()}
    if isinstance(value, list):
        return [plain_copy(item) for item in value]
    return value


def _dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


# The tracking types call their note *before* a change, so the store can keep
# the earlier value of the record that is about to change.


class _Node(dict):
    """A record, or an object inside one."""

    def __init__(self, data: dict, note: Callable[[], None]):
        super().__init__()
        self._note = note
        for key, item in data.items():
            super().__setitem__(key, _coerce(item, note))

    def __setitem__(self, key, value) -> None:
        self._note()
        super().__setitem__(key, _coerce(value, self._note))

    def __delitem__(self, key) -> None:
        self._note()
        super().__delitem__(key)

    def update(self, other=(), **kwargs) -> None:
        for key, value in dict(other, **kwargs).items():
            self[key] = value

    def setdefault(self, key, default=None):
        if key not in self:
            self[key] = default
        return self[key]

    def pop(self, key, *default):
        self._note()
        return super().pop(key, *default)

    def clear(self) -> None:
        self._note()
        super().clear()

    def popitem(self):
        self._note()
        return super().popitem()


class _Bag(list):
    """A list. An append is noted apart from an edit of what is already there."""

    def __init__(self, items: list, note: Callable[[], None], append_note: Callable[[], None] | None = None):
        super().__init__(_coerce(item, note) for item in items)
        self._note = note
        self._append_note = append_note or note

    def append(self, item) -> None:
        self._append_note()
        super().append(_coerce(item, self._note))

    def extend(self, items) -> None:
        for item in list(items):
            self.append(item)

    def __iadd__(self, items):
        self.extend(items)
        return self

    def __setitem__(self, index, value) -> None:
        self._note()
        if isinstance(index, slice):
            super().__setitem__(index, [_coerce(item, self._note) for item in value])
        else:
            super().__setitem__(index, _coerce(value, self._note))

    def __delitem__(self, index) -> None:
        self._note()
        super().__delitem__(index)

    def insert(self, index, item) -> None:
        self._note()
        super().insert(index, _coerce(item, self._note))

    def pop(self, index=-1):
        self._note()
        return super().pop(index)

    def remove(self, value) -> None:
        self._note()
        super().remove(value)

    def clear(self) -> None:
        self._note()
        super().clear()

    def sort(self, **kwargs) -> None:
        self._note()
        super().sort(**kwargs)

    def reverse(self) -> None:
        self._note()
        super().reverse()


class _Coll(dict):
    """One collection of records by id."""

    def __init__(self, items: dict, store: "TrackedStore", name: str):
        super().__init__()
        self._store = store
        self._name = name
        for key, value in items.items():
            self._put(key, value)

    def _put(self, key, value) -> None:
        super().__setitem__(key, _coerce(value, lambda: self._store._touch(self._name, key)))

    def _drop(self, key) -> None:
        super().pop(key, None)

    def __setitem__(self, key, value) -> None:
        self._store._touch(self._name, key)
        self._put(key, value)

    def __delitem__(self, key) -> None:
        if key not in self:
            raise KeyError(key)
        self._store._touch(self._name, key)
        self._drop(key)

    def pop(self, key, *default):
        if key not in self:
            if default:
                return default[0]
            raise KeyError(key)
        value = self[key]
        del self[key]
        return value

    def setdefault(self, key, default=None):
        if key not in self:
            self[key] = default
        return self[key]

    def update(self, other=(), **kwargs) -> None:
        for key, value in dict(other, **kwargs).items():
            self[key] = value

    def clear(self) -> None:
        for key in list(self):
            del self[key]


def _coerce(value: Any, note: Callable[[], None]) -> Any:
    if isinstance(value, dict):
        return _Node(value, note)
    if isinstance(value, (list, tuple)):
        return _Bag(list(value), note)
    return value


class TrackedStore:
    """One live workspace, what has changed in it, and how to put it back.

    A subclass provides ``_refresh`` (take up what another writer published),
    ``_committed`` (the published revision) and ``_publish`` (write one change,
    or raise and leave nothing written).
    """

    def __init__(self) -> None:
        self._canonical: dict[str, Any] | None = None
        self._before: dict[tuple[str, str], Any] = {}
        self._event_count = 0
        self._events_before: list | None = None
        self._held = False

    def load(self) -> dict[str, Any]:
        """A detached copy. Editing it does not change the store."""
        return plain_copy(self.borrow())

    export = load

    def borrow(self) -> dict[str, Any]:
        """The live workspace. The engine changes it and then saves it.

        Changes left by an operation that failed before its save are put back
        here, so they are neither read nor published by the next operation.
        """
        if not self._held:
            self.rollback()
            self._refresh()
        assert self._canonical is not None
        return self._canonical

    @contextmanager
    def hold(self) -> Iterator[dict[str, Any]]:
        """Several operations on one live workspace. Leaving without a save undoes them."""
        workspace = self.borrow()
        self._held = True
        try:
            yield workspace
        finally:
            self._held = False
            self.rollback()

    def save(self, workspace: dict[str, Any]) -> None:
        """Publish the workspace as one change, or raise and publish nothing."""
        if workspace.get("schema") not in ACCEPTED_SCHEMAS:
            raise ValueError(f"unsupported workspace schema: {workspace.get('schema')!r}")
        live = workspace is self._canonical
        expected = int(workspace.get("revision") or 0)
        try:
            with self._writing():
                current = self._committed()
                if expected != current or (live and workspace is not self._canonical):
                    raise JethroError(
                        "store.conflict",
                        f"the workspace revision is {current}; this save was based on {expected}",
                    )
                if live:
                    patch = self._live_patch()
                    if not patch:
                        return  # nothing to say, so there is no new revision
                    self._publish(patch, current + 1)
                else:
                    self.rollback()
                    self._refresh()
                    incoming = migrate_workspace(plain_copy(workspace))
                    self._publish(_difference(self._canonical, incoming), current + 1)
            if not live:
                self._adopt(incoming)
        except BaseException:
            self.rollback()
            raise
        self._canonical["revision"] = current + 1
        self._settle()

    def rollback(self) -> None:
        """Put back every record changed since the last save or load."""
        if self._canonical is None:
            return
        for (name, key), before in self._before.items():
            if before is _ABSENT:
                self._canonical[name]._drop(key)
            else:
                self._canonical[name]._put(key, before)
        events = self._canonical["events"]
        if self._events_before is not None:
            self._canonical["events"] = self._event_bag(self._events_before)
        elif len(events) > self._event_count:
            list.__delitem__(events, slice(self._event_count, None))
        self._settle()

    def _refresh(self) -> None:
        raise NotImplementedError

    def _committed(self) -> int:
        raise NotImplementedError

    def _publish(self, patch: dict[str, Any], revision: int) -> None:
        raise NotImplementedError

    @contextmanager
    def _writing(self) -> Iterator[None]:
        yield

    def _touch(self, name: str, key: str) -> None:
        if (name, key) not in self._before:
            record = dict.get(self._canonical[name], key, _ABSENT) if self._canonical else _ABSENT
            self._before[(name, key)] = record if record is _ABSENT else plain_copy(record)

    def _touch_events(self) -> None:
        if self._events_before is None:
            self._events_before = plain_copy(self._canonical["events"][: self._event_count])

    def _settle(self) -> None:
        self._before.clear()
        self._events_before = None
        self._event_count = len(self._canonical["events"])

    def _event_bag(self, events: list) -> _Bag:
        return _Bag(events, self._touch_events, lambda: None)

    def _adopt(self, data: dict[str, Any]) -> None:
        """Make ``data`` the live workspace. ``data`` is already migrated."""
        live: dict[str, Any] = {"schema": SCHEMA, "revision": int(data.get("revision") or 0)}
        for name in COLLECTIONS:
            live[name] = _Coll(data.get(name) or {}, self, name)
        live["events"] = self._event_bag(data.get("events") or [])
        self._canonical = live
        self._settle()

    def _take(self, patch: dict[str, Any]) -> None:
        """Take up a change another writer published, without reading the rest again."""
        self.rollback()
        for name, records in (patch.get("upserts") or {}).items():
            for key, record in records.items():
                self._canonical[name]._put(key, record)
        for name, keys in (patch.get("deletes") or {}).items():
            for key in keys:
                self._canonical[name]._drop(key)
        self._canonical["events"].extend(patch.get("events_append") or [])
        self._canonical["revision"] = patch["revision"]
        self._settle()

    def _live_patch(self) -> dict[str, Any]:
        upserts: dict[str, dict] = {}
        deletes: dict[str, list[str]] = {}
        for (name, key), before in self._before.items():
            record = self._canonical[name].get(key, _ABSENT)
            if record is _ABSENT:
                if before is not _ABSENT:
                    deletes.setdefault(name, []).append(key)
            elif before is _ABSENT or record != before:
                upserts.setdefault(name, {})[key] = plain_copy(record)
        patch = _patch(upserts, deletes)
        events = self._canonical["events"]
        if self._events_before is not None and events[: self._event_count] != self._events_before:
            patch["events"] = plain_copy(events)
        elif len(events) > self._event_count:
            patch["events_append"] = plain_copy(events[self._event_count:])
        return patch


def _patch(upserts: dict, deletes: dict) -> dict[str, Any]:
    patch: dict[str, Any] = {}
    if upserts:
        patch["upserts"] = upserts
    if deletes:
        patch["deletes"] = deletes
    return patch


def _difference(before: dict[str, Any], after: dict[str, Any]) -> dict[str, Any]:
    upserts: dict[str, dict] = {}
    deletes: dict[str, list[str]] = {}
    for name in COLLECTIONS:
        old = before.get(name) or {}
        new = after.get(name) or {}
        changed = {key: value for key, value in new.items() if key not in old or old[key] != value}
        removed = sorted(key for key in old if key not in new)
        if changed:
            upserts[name] = changed
        if removed:
            deletes[name] = removed
    patch = _patch(upserts, deletes)
    old_events = list(before.get("events") or [])
    new_events = list(after.get("events") or [])
    if new_events[: len(old_events)] != old_events:
        patch["events"] = new_events
    elif len(new_events) > len(old_events):
        patch["events_append"] = new_events[len(old_events):]
    return patch


class JsonStore(TrackedStore):
    """A journal at ``path``, or memory when no path is given."""

    def __init__(self, path: str | Path | None = None):
        super().__init__()
        self.path = Path(path) if path is not None else None
        self._sig: tuple[int, int, int] | None = None
        # The file already is a journal in the current form, so a change can be appended.
        self._appendable = False
        self._end = 0
        self._adopt(empty_workspace())

    @contextmanager
    def _writing(self) -> Iterator[None]:
        if self.path is None:
            yield
            return
        import fcntl

        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.with_name(self.path.name + ".lock").open("a+b") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            yield

    def _refresh(self) -> None:
        if self.path is None:
            return
        sig = self._stat()
        if sig == self._sig:
            return
        if not self._take_tail(sig):
            data, self._appendable = self._read()
            self._adopt(data)
        self._sig = sig

    def _take_tail(self, sig) -> bool:
        """Take up only the lines another writer appended. False when the file must be read again."""
        if not (self._appendable and sig and self._sig and sig[0] == self._sig[0] and sig[2] >= self._end):
            return False
        with self.path.open("rb") as handle:
            handle.seek(self._end)
            tail = handle.read()
        lines = tail[: tail.rfind(b"\n") + 1].split(b"\n")[:-1]
        patches = [_parse(line) for line in lines]
        expected = int(self._canonical["revision"])
        for patch in patches:
            expected += 1
            if not isinstance(patch, dict) or patch.get("revision") != expected or "events" in patch:
                return False
        for patch in patches:
            self._take(patch)
        self._end += sum(len(line) + 1 for line in lines)
        return True

    def _committed(self) -> int:
        """The revision on disk. If another writer moved it, the live workspace is replaced."""
        self._refresh()
        return int(self._canonical["revision"])

    def _publish(self, patch: dict[str, Any], revision: int) -> None:
        if self.path is None:
            return
        line = (_dumps({"revision": revision, **patch}) + "\n").encode("utf-8")
        if self._appendable:
            self._append(line)
        else:
            self._rewrite(line)
            self._appendable = True
        self._sig = self._stat()

    def _append(self, line: bytes) -> None:
        with self.path.open("r+b") as handle:
            end = _complete_length(handle)
            handle.truncate(end)
            handle.seek(end)
            try:
                handle.write(line)
                handle.flush()
                os.fsync(handle.fileno())
                self._end = end + len(line)
            except BaseException:
                os.ftruncate(handle.fileno(), end)
                raise

    def _rewrite(self, line: bytes) -> None:
        """Start a journal that holds everything an older file held, then this change.

        The older file is kept beside it under its own name plus ``.bak``, or
        ``.bak2`` and so on when that name is taken.
        """
        header = {"schema": JOURNAL_SCHEMA, "workspace": SCHEMA}
        body = (_dumps(header) + "\n").encode("utf-8")
        if self.path.is_file() and self.path.stat().st_size:
            held, _ = self._read()
            whole = {name: held[name] for name in COLLECTIONS if held[name]}
            base = {"revision": held["revision"], "upserts": whole, "events": held["events"]}
            body += (_dumps(base) + "\n").encode("utf-8")
            kept, number = self.path.with_name(self.path.name + ".bak"), 1
            while kept.exists():  # an earlier version's file may already have that name
                number += 1
                kept = self.path.with_name(f"{self.path.name}.bak{number}")
            _write_synced(kept, self.path.read_bytes())
        temporary = self.path.with_name(self.path.name + ".tmp")
        _write_synced(temporary, body + line)
        os.replace(temporary, self.path)
        self._end = len(body) + len(line)

    def _stat(self) -> tuple[int, int, int] | None:
        if self.path is None or not self.path.is_file():
            return None
        stat = self.path.stat()
        return (stat.st_ino, stat.st_mtime_ns, stat.st_size)

    def _read(self) -> tuple[dict[str, Any], bool]:
        """The workspace on disk, and whether a change can be appended to that file.

        A file that is neither a journal nor a snapshot is refused. It is never
        read as an empty workspace, because the next save would replace it.
        """
        if not self.path.is_file() or not self.path.stat().st_size:
            return empty_workspace(), False
        raw = self.path.read_bytes()
        first, _, rest = raw.partition(b"\n")
        header = _parse(first)
        if isinstance(header, dict) and header.get("schema") in {JOURNAL_SCHEMA, PREVIOUS_JOURNAL_SCHEMA}:
            held = header.get("workspace") if header["schema"] == JOURNAL_SCHEMA else "jethro.workspace.v2"
            if held not in ACCEPTED_SCHEMAS:
                raise ValueError(f"unsupported workspace schema: {held!r}")
            workspace = empty_workspace()
            workspace["schema"] = held
            complete = rest[: rest.rfind(b"\n") + 1]
            self._end = len(first) + 1 + len(complete)
            for index, line in enumerate(complete.split(b"\n")[:-1], start=2):
                if not line.strip():
                    continue
                patch = _parse(line)
                if not isinstance(patch, dict):
                    raise ValueError(f"torn or corrupt journal at line {index}")
                _apply_patch(workspace, patch)
            return migrate_workspace(workspace), held == SCHEMA
        data = _parse(raw)
        if not isinstance(data, dict) or data.get("schema") not in ACCEPTED_SCHEMAS:
            found = data.get("schema") if isinstance(data, dict) else None
            raise ValueError(f"unsupported workspace schema: {found!r}; this is not a Jethro journal or snapshot")
        return migrate_workspace(data), False


def _parse(raw: bytes) -> Any:
    try:
        return json.loads(raw.decode("utf-8"))
    except ValueError:
        return None


def _write_synced(path: Path, body: bytes) -> None:
    with path.open("wb") as handle:
        handle.write(body)
        handle.flush()
        os.fsync(handle.fileno())


def _complete_length(handle) -> int:
    """The length up to the last complete line. A torn tail is not a commit."""
    end = handle.seek(0, os.SEEK_END)
    while end:
        start = max(0, end - 65536)
        handle.seek(start)
        found = handle.read(end - start).rfind(b"\n")
        if found >= 0:
            return start + found + 1
        end = start
    return 0


def _apply_patch(workspace: dict[str, Any], patch: dict[str, Any]) -> None:
    for name, records in (patch.get("upserts") or {}).items():
        if name not in COLLECTIONS or not isinstance(records, dict):
            raise ValueError(f"the journal names an unknown collection: {name!r}")
        workspace[name].update(records)
    for name, identifiers in (patch.get("deletes") or {}).items():
        if name not in COLLECTIONS:
            raise ValueError(f"the journal names an unknown collection: {name!r}")
        for record_id in identifiers or []:
            workspace[name].pop(record_id, None)
    if isinstance(patch.get("events"), list):
        workspace["events"] = list(patch["events"])
    elif isinstance(patch.get("events_append"), list):
        workspace["events"].extend(patch["events_append"])
    if "revision" in patch:
        workspace["revision"] = patch["revision"]
