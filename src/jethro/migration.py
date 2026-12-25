"""Move a whole workspace from one store to another, or from an older version.

Nothing is dropped quietly. The destination is read back and compared before
the import is reported, and the source is not changed.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from jethro.errors import JethroError
from jethro.model import contextual_id, empty_workspace, migrate_workspace, new_id
from jethro.projection import _Index, unjudged_intents
from jethro.store import COLLECTIONS, JsonStore, TrackedStore

_ADMIN = "jethro-host"
_SCOPE = "jethro"


def open_store(path: str | Path) -> TrackedStore:
    """A directory is a Tirzah record log. Anything else is a JSON journal."""
    path = Path(path)
    if path.is_dir():
        from jethro.tirzah_store import TirzahStore

        return TirzahStore(path)
    return JsonStore(path)


def import_workspace(source: str | Path, destination: TrackedStore, *, clock=None) -> dict[str, Any]:
    """Copy ``source`` into an empty ``destination`` and report what was carried."""
    from jethro.engine import _default_clock

    source = Path(source)
    if not source.exists():
        raise JethroError("migration.source", f"there is no workspace at {source}")
    held = destination.load()
    if held["revision"] or any(held[name] for name in COLLECTIONS):
        raise JethroError("migration.destination", "the destination already holds a workspace")
    recovered: list[str] = []
    if source.is_file() and _is_snapshot(source):
        workspace, recovered = read_snapshot(source)
        kind = "tirzah-snapshot"
    else:
        workspace = open_store(source).load()
        kind = "tirzah-record-log" if source.is_dir() else "json"
    revision = workspace["revision"]
    workspace["revision"] = 0
    reason = f"imported from {source.name} ({kind}) at revision {revision}"
    if recovered:
        reason += "; recovered from earlier source revisions: " + ", ".join(recovered)
    workspace["events"].append({
        "id": new_id("event"), "at": (clock or _default_clock)(), "task_id": None,
        "kind": "workspace_imported", "reason": reason, "before": None, "after": None,
    })
    destination.save(workspace)
    found = destination.load()
    for name in (*COLLECTIONS, "events"):
        if found[name] != workspace[name]:
            raise JethroError("migration.fidelity", f"{name} did not read back as it was written")
    return {
        "source": str(source),
        "kind": kind,
        "source_revision": revision,
        "revision": found["revision"],
        "recovered": recovered,
        "settled_elsewhere": settled_elsewhere(found),
        "sufficiency_uncertain": sufficiency_uncertain(found),
        "counts": {name: len(found[name]) for name in (*COLLECTIONS, "events") if found[name]},
    }


def settled_elsewhere(workspace: dict[str, Any]) -> list[dict[str, str]]:
    """Questions asked for one intent or participant that a result for no particular one closed.

    Before 0.4 any new realisation did this. It may have been right, so the
    notices stay closed. ``Engine.reconsider`` asks again where it was not.
    """
    return [
        {"task_id": note["task_id"], "scope": note["scope"], "notice_id": note["id"], "status": note["status"]}
        for note in sorted(workspace["reconsiderations"].values(), key=lambda row: row["id"])
        if note["scope"] != "*" and note["status"] in {"answered", "confirmed"}
        and contextual_id(note["task_id"], note["scope"]) not in workspace["realisations"]
        and not (workspace["realisations"].get(note["task_id"]) or {}).get("holds_everywhere_because")
    ]


def sufficiency_uncertain(workspace: dict[str, Any]) -> list[dict[str, Any]]:
    """Tasks whose result was judged sufficient in general, with the intents nobody has judged it for.

    0.4 took such a result as sufficient for every intent. One call of
    ``record_sufficiency`` with ``intents`` or ``holds_everywhere_because``
    says so where that is right.
    """
    index = _Index(workspace)
    found = ((task_id, unjudged_intents(workspace, task_id, index)) for task_id in sorted(workspace["tasks"]))
    return [{"task_id": task_id, "intents": intents} for task_id, intents in found if intents]


def _is_snapshot(path: Path) -> bool:
    """Whether a file is Tirzah's experimental semantic snapshot, not a Jethro file."""
    with path.open("rb") as handle:
        head = handle.read(1)
    if head != b"{":
        return False
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except ValueError:
        return False  # a journal has one document per line
    return isinstance(data, dict) and not str(data.get("schema") or "").startswith("jethro.")


def read_snapshot(path: str | Path) -> tuple[dict[str, Any], list[str]]:
    """Read a Jethro 0.2 workspace from Tirzah's experimental snapshot store.

    0.2 stored a task and its realisation under one source key, so one replaced
    the other. The replaced record is still an earlier revision of that source.
    It is taken from there, and its name is returned.
    """
    try:
        from tirzah.experimental import consumer
    except ImportError as exc:
        raise JethroError("tirzah.missing", "reading a 0.2 snapshot needs Tirzah's experimental consumer") from exc
    try:
        engine = consumer.open_json(path, administrator=_ADMIN)

        def text(key: str, revision: int) -> dict:
            return json.loads(engine.read(_ADMIN, consumer.Ref("source", key, revision))["text"])

        latest = engine.latest(_ADMIN, _SCOPE, "source", "src-workspace")
        meta = text("src-workspace", latest.revision)
        workspace = empty_workspace()
        workspace["schema"] = meta["schema"]
        workspace["revision"] = int(meta["revision"])
        recovered = []
        for manifest in meta["manifests"]:
            pinned: dict[str, int] = {}
            for item in text(manifest["key"], manifest["revision"])["items"]:
                pinned[item["key"]] = max(item["revision"], pinned.get(item["key"], 0))
            for key, revision in pinned.items():
                taken: set[str] = set()
                for number in range(revision, 0, -1):
                    body = text(key, number)
                    collection, record = body["collection"], body["record"]
                    if collection in taken:
                        continue
                    if number != revision:
                        recovered.append(f"{collection}:{_key(record)}")
                    taken.add(collection)
                    if collection == "events":
                        workspace["events"].append(record)
                    else:
                        workspace[collection][_key(record)] = record
    except (consumer.Unavailable, consumer.Bounds, ValueError, KeyError) as exc:
        raise JethroError(
            "migration.source",
            f"{path} could not be read as a Jethro 0.2 snapshot ({type(exc).__name__}: {exc}). A snapshot over "
            "one mebibyte needs the Tirzah revision of pull request 95 on the path for this one step.",
        ) from exc
    workspace["events"].sort(key=lambda row: (row.get("at") or "", row["id"]))
    return migrate_workspace(workspace), sorted(recovered)


def _key(record: dict) -> str:
    """0.2 kept realisations by task id and definitions by digest, without an ``id``."""
    return record.get("id") or record.get("task_id") or record["content_sha256"]
