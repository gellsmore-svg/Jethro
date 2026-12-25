"""A Jethro workspace on Tirzah's record log.

The log is the authoritative, readable file. The SQLite index beside it is
derived and rebuildable. Tirzah supplies entities, assertions, transactions,
locking and recovery, and has no word for a task. This module supplies the
mapping, and nothing else:

- Every record is an entity named ``{collection}:{record id}``. A task and its
  realisation are therefore two entities, whatever their ids are.
- Events, results, runs and archives never change, so the entity holds them.
- Any other record's current state is a ``record_state`` assertion. A change
  supersedes it, and the earlier state stays in the log.
- A relationship is also an assertion from one entity to the other, named by
  its kind. References such as ``realisation_of`` are assertions as well.
- A task whose outcome relies on another task, or on a reference, also has one
  ``relies_on`` assertion, whatever the relationship is called. Tirzah can
  follow that one predicate as far as it goes.
- One save is one Tirzah transaction, and it checks the workspace revision
  inside that transaction.
"""

from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

from jethro.errors import JethroError
from jethro.model import ACCEPTED_SCHEMAS, SCHEMA, empty_workspace, migrate_workspace, realisation_key, standing_id
from jethro.projection import relies
from jethro.store import TrackedStore, _difference, plain_copy

AUTHORITY = "jethro"
MAPPING = 1
STATE = "record_state"
ROOT = "workspace"
RELIES = "relies_on"
IMMUTABLE = ("events", "results", "runs", "grounds", "known_revisions", "archives")

# field -> (predicate, collection the field names). Contextual scopes are not
# listed: they qualify a record and are read from it.
REFERENCES: dict[str, dict[str, tuple[str, str]]] = {
    "intents": {"holder": ("held_by", "participants")},
    "outcomes": {"intent_id": ("outcome_of", "intents")},
    "results": {"task_id": ("result_of", "tasks"), "execution_ids": ("produced_by", "executions")},
    "grounds": {
        "origin_task_id": ("ground_about", "tasks"),
        "origin_reference_id": ("ground_about", "references"),
    },
    "known_revisions": {"reference_id": ("revision_of", "references")},
    "runs": {"task_id": ("run_of", "tasks"), "binding_id": ("run_under", "relationships")},
    "archives": {"task_id": ("archive_of", "tasks")},
    "events": {"task_id": ("concerns", "tasks")},
    "executions": {"task_id": ("execution_of", "tasks"), "participant_id": ("executed_by", "participants"),
                   "joins": ("cooperates_with", "executions")},
    "realisations": {"task_id": ("realisation_of", "tasks"), "evidence_id": ("established_by", "results")},
    "pertinences": {"task_id": ("assesses", "tasks")},
    "conditions": {"task_id": ("condition_on", "tasks")},
    "reconsiderations": {
        "task_id": ("reconsiders", "tasks"),
        "origin_task_id": ("reconsideration_arises_from", "tasks"),
        "origin_reference_id": ("reconsideration_arises_from", "references"),
        "ground_id": ("reconsidered_on", "grounds"),
    },
}
_TARGETS = {
    "serves_intent": ("intents",),
    "contributes_to_outcome": ("outcomes",),
    "arises_from": ("circumstances", "references"),
    "rests_on": ("references",),
    "about": ("references",),
    "proposed_for": ("participants",),
    "undertaken_by": ("participants",),
    "contributes_as": ("participants",),
    "realised_by": ("definitions",),
    "evidenced_by": ("results", "runs"),
    "becomes_pertinent_when": ("conditions",),
    "reopens_when": ("conditions",),
    "instance_of": ("recurrences",),
}
_CLASS = {"inferred": "inferred", "recommended": "proposed"}


class TirzahStore(TrackedStore):
    """``path`` is a directory. ``instance`` lets one log hold several workspaces."""

    def __init__(self, path: str | Path, *, instance: str = "jethro"):
        super().__init__()
        self.path = Path(path)
        self.instance = instance
        if self.path.is_file():
            raise JethroError(
                "tirzah.snapshot",
                f"{self.path} is a file. Jethro keeps a Tirzah record log in a directory. "
                "Import a 0.2 snapshot with: jethro migrate SOURCE DESTINATION",
            )
        self._errors, record_log = _tirzah()
        with self._translated():
            self.log = record_log.open(self.path)
        self._seen: int | None = None
        # What an older version left in the log. The next save brings it up to date.
        self._older: dict[str, Any] | None = None
        self._adopt(empty_workspace())

    def close(self) -> None:
        self.log.close()

    def save(self, workspace: dict[str, Any]) -> None:
        try:
            with self._translated():
                super().save(workspace)
        except BaseException as exc:
            # Whether the change was published is the log's to say. Read it again.
            # A refused save wrote nothing, and what the other writer did has been taken up.
            if not (isinstance(exc, JethroError) and exc.code == "store.conflict"):
                self._seen = None
            raise

    # Bounded reads that do not load the workspace.

    def record(self, collection: str, record_id: str) -> dict[str, Any] | None:
        """One current record, by its own id."""
        with self._reading() as present:
            if not present:
                return None
            entity = self.log.get_entity(self.instance, _entity(collection, record_id))
            if entity is None:
                return None
            if collection in IMMUTABLE:
                return entity["payload"]["record"]
            state = self._state(entity["entity_id"])
            return None if state is None else state["literal"]

    def revisions(self, collection: str, record_id: str, *, limit: int | None = 100, offset: int = 0) -> list[dict]:
        """The states one record has had, oldest first, with the workspace revision of each."""
        with self._reading() as present:
            if not present:
                return []
            page = self.log.query_assertions(
                self.instance, subject_id=_entity(collection, record_id), predicate=STATE,
                status=None, limit=limit, offset=offset,
            )
        return [
            {
                "collection": collection,
                "workspace_revision": row["provenance"]["workspace_revision"],
                "status": row["status"],
                "record": row["literal"],
            }
            for row in page.rows
        ]

    def related(
        self, collection: str, record_id: str, predicate: str, *,
        direction: str = "out", limit: int | None = 100, offset: int = 0,
    ) -> dict[str, Any]:
        """Records related to one record by an active relationship or reference."""
        with self._reading() as present:
            if not present:
                return {"total": 0, "complete": True, "items": []}
            page = self.log.traverse(
                self.instance, _entity(collection, record_id), predicate,
                direction=direction, limit=limit, offset=offset,
            )
        items = []
        for row in page.rows:
            other = row["object_id"] if row["direction"] == "out" else row["subject_id"]
            kind, _, identifier = other.partition(":")
            items.append({"collection": kind, "id": identifier, "direction": row["direction"]})
        return {"total": page.total, "complete": page.complete, "items": items}

    def affected(self, collection: str, record_id: str, *, limit: int = 1000) -> dict[str, Any]:
        """The tasks whose outcomes rely on this task or reference, nearest first, from the index.

        This is what a change could reach. It does not look at the aspects,
        the revision or the context that a reliance is narrowed to, and
        ``Engine.reconsider`` and ``reference_changed`` do.
        """
        start = _entity(collection, record_id)
        with self._reading() as present:
            if not present or self.log.get_entity(self.instance, start) is None:
                return {"complete": True, "items": []}
            found = self.log.reach(self.instance, [start], [(RELIES, "in")], limit=limit)
        return {
            "complete": found["complete"],
            "items": [
                {
                    "task_id": _identifier(item["entity_id"]), "depth": item["depth"],
                    "reached_from": list(dict.fromkeys(_identifier(step["entity_id"]) for step in item["reached_from"])),
                }
                for item in found["items"] if item["entity_id"] != start
            ],
        }

    def task_history(self, task_id: str, *, limit: int | None = 100, offset: int = 0) -> dict[str, Any]:
        """One page of the events that concern a task, oldest first."""
        with self._reading():
            page = self.related("tasks", task_id, "concerns", direction="in", limit=limit, offset=offset)
            events = [self.record("events", item["id"]) for item in page["items"]]
        return {"total": page["total"], "complete": page["complete"], "events": events}

    def load_at(self, revision: int) -> dict[str, Any]:
        """The workspace as it was after the save that produced ``revision``."""
        if revision == 0:
            return empty_workspace()
        with self._reading() as present:
            marker = present and self.log.get_assertion(self.instance, f"{ROOT}@{revision:012d}")
            if not marker:
                raise JethroError("store.revision", f"there is no workspace revision {revision}")
            return migrate_workspace(self._read(at=marker["revision"]))

    def verify(self) -> dict[str, Any]:
        """Replay the log and compare it with the index. This reads the whole log."""
        with self._translated():
            return self.log.verify()

    @contextmanager
    def _reading(self) -> Iterator[bool]:
        with self._translated(), self.log.reading():
            yield self.log.has_instance(self.instance)

    @contextmanager
    def _translated(self) -> Iterator[None]:
        try:
            yield
        except self._errors as exc:
            raise JethroError("tirzah.divergence", str(exc)) from exc

    @contextmanager
    def _writing(self) -> Iterator[None]:
        with self.log.transaction():
            yield

    def _refresh(self) -> None:
        with self._reading() as present:
            seen = self.log.instance_revision(self.instance) if present else 0
            if seen == self._seen:
                return
            if self._seen and self._older is None:
                self._take_changes(self.log.changes(self.instance, self._seen))
            else:
                held = self._read() if present else empty_workspace()
                self._older = plain_copy(held) if held["schema"] != SCHEMA else None
                self._adopt(migrate_workspace(held))
            self._seen = seen

    def _take_changes(self, found: dict[str, Any]) -> None:
        """Take up what another writer published since this store last read the log."""
        patch: dict[str, Any] = {"upserts": {}, "deletes": {}, "revision": self._canonical["revision"]}
        events = []
        for row in found["entities"]:
            if row["entity_type"] == "events":
                events.append(row["payload"])
            elif row["entity_type"] in IMMUTABLE:
                patch["upserts"].setdefault(row["entity_type"], {})[row["payload"]["id"]] = row["payload"]["record"]
        patch["events_append"] = [row["record"] for row in sorted(events, key=lambda row: row["position"])]
        gone = [self.log.get_assertion(self.instance, row["assertion_id"]) for row in found["retractions"]]
        states = {row["subject_id"]: None for row in gone if row["predicate"] == STATE}
        for row in found["assertions"]:
            if row["predicate"] == STATE and row["status"] == "active":
                states[row["subject_id"]] = row["literal"]
        for entity_id, record in states.items():
            if entity_id == ROOT:
                if record["schema"] != SCHEMA:
                    raise JethroError("tirzah.divergence", f"unsupported workspace schema: {record['schema']!r}")
                patch["revision"] = record["revision"]
                continue
            collection, _, identifier = entity_id.partition(":")
            if record is not None:
                key = realisation_key(record) if collection == "realisations" else identifier
                patch["upserts"].setdefault(collection, {})[key] = record
                continue
            for key, held in self._canonical[collection].items():
                if held.get("id", key) == identifier:
                    patch["deletes"].setdefault(collection, []).append(key)
        self._take(patch)

    def _committed(self) -> int:
        self._refresh()
        return int(self._canonical["revision"])

    def _read(self, at: int | None = None) -> dict[str, Any]:
        log, instance = self.log, self.instance
        workspace = empty_workspace()
        for collection in IMMUTABLE:
            rows = [
                row["payload"] for row in log.query_entities(instance, entity_type=collection, limit=None).rows
                if at is None or row["revision"] <= at
            ]
            if collection == "events":
                rows.sort(key=lambda row: row["position"])
                workspace["events"] = [row["record"] for row in rows]
            else:
                workspace[collection] = {row["record"]["id"]: row["record"] for row in rows}
        status = "active" if at is None else None
        latest: dict[str, dict] = {}
        for row in log.query_assertions(instance, predicate=STATE, status=status, limit=None).rows:
            if at is not None:
                if row["revision"] > at:
                    continue
                if row["status"] == "retracted":
                    if log.get_retraction(instance, row["assertion_id"])["revision"] <= at:
                        continue
                if row["subject_id"] in latest and latest[row["subject_id"]]["revision"] > row["revision"]:
                    continue
            latest[row["subject_id"]] = row
        for entity_id, row in latest.items():
            if entity_id == ROOT:
                meta = row["literal"]
                if meta["schema"] not in ACCEPTED_SCHEMAS:
                    raise JethroError("tirzah.divergence", f"unsupported workspace schema: {meta['schema']!r}")
                workspace["schema"], workspace["revision"] = meta["schema"], meta["revision"]
                continue
            collection, _, identifier = entity_id.partition(":")
            record = row["literal"]
            workspace[collection][realisation_key(record) if collection == "realisations" else identifier] = record
        return workspace

    def _publish(self, patch: dict[str, Any], revision: int) -> None:
        if "events" in patch:
            raise JethroError("history.append_only", "recorded events are not edited or removed")
        write = _Change(self.log, self.instance, revision)
        older = self._older
        if older is not None:
            patch = _combined(_difference(older, migrate_workspace(plain_copy(older))), patch)
        if not self.log.has_instance(self.instance):
            self.log.create_instance(
                self.instance, config={"consumer": "jethro", "mapping": MAPPING}, authority=AUTHORITY,
            )
            write.entity(ROOT, ROOT, {})
        write.state(ROOT, {"revision": revision, "schema": SCHEMA}, "accepted", self._state(ROOT))
        for collection, keys in (patch.get("deletes") or {}).items():
            for key in keys:
                self._remove(write, collection, self._identity(collection, key))
        upserts = patch.get("upserts") or {}
        previous = {}
        for collection, records in upserts.items():
            for key, record in records.items():
                entity_id = _entity(collection, record.get("id") or key)
                payload = {"collection": collection, "id": record.get("id") or key}
                if collection in IMMUTABLE:
                    payload["record"] = record
                write.entity(entity_id, collection, payload)
                if collection not in IMMUTABLE:
                    previous[entity_id] = self._state(entity_id)
                    write.state(entity_id, record, _CLASS.get(record.get("basis"), "accepted"), previous[entity_id])
        for position, event in enumerate(patch.get("events_append") or [], start=self._event_count):
            write.entity(
                _entity("events", event["id"]), "events",
                {"collection": "events", "id": event["id"], "position": position, "record": event},
            )
            self._refer(write, "events", _entity("events", event["id"]), event, None, link=f"event@{position:012d}")
        for collection, records in upserts.items():
            for key, record in records.items():
                entity_id = _entity(collection, record.get("id") or key)
                before = previous.get(entity_id)
                self._refer(write, collection, entity_id, record, None if before is None else before["literal"])
                if collection == "relationships":
                    self._relate(write, record, None if before is None else before["literal"])
        if older is not None:
            for record in older["relationships"].values():
                if record["status"] == "active" and record["id"] not in (upserts.get("relationships") or {}):
                    self._rely(write, record)
            self._older = None
        # This revision belongs to the transaction that is about to be published.
        self._seen = self.log.instance_revision(self.instance)

    def _identity(self, collection: str, key: str) -> str:
        if collection != "realisations" or self.log.get_entity(self.instance, _entity(collection, key)):
            return key
        return standing_id(key)

    def _state(self, entity_id: str) -> dict[str, Any] | None:
        rows = self.log.query_assertions(
            self.instance, subject_id=entity_id, predicate=STATE, status="active", limit=1,
        ).rows
        return rows[0] if rows else None

    def _remove(self, write: "_Change", collection: str, record_id: str) -> None:
        if collection in IMMUTABLE:
            raise JethroError("history.append_only", f"a record in {collection} is not removed")
        entity_id = _entity(collection, record_id)
        for row in self.log.query_assertions(self.instance, subject_id=entity_id, limit=None).rows:
            write.retract(row["assertion_id"])
        if collection == "relationships":
            for row in self._links_of(record_id):
                write.retract(row["assertion_id"])
            self._rely_no_more(write, record_id)

    def _refer(self, write, collection, entity_id, record, before, *, link=None) -> None:
        for field, (predicate, target) in REFERENCES.get(collection, {}).items():
            value, old = record.get(field), (before or {}).get(field)
            if before is not None and value == old:
                continue
            if old:
                for row in self.log.query_assertions(
                    self.instance, subject_id=entity_id, predicate=predicate, limit=None,
                ).rows:
                    write.retract(row["assertion_id"])
            # A caller may name a holder, or a binding, that this workspace does not hold.
            for number, one in enumerate(value if isinstance(value, list) else [value] if value else []):
                if self.log.get_entity(self.instance, _entity(target, one)):
                    name = (link or f"{entity_id}>{predicate}") + (f">{number}" if number else "")
                    write.link(name, entity_id, predicate, _entity(target, one))

    def _relate(self, write, record, before) -> None:
        active, was = record["status"] == "active", before is not None and before["status"] == "active"
        relied = was and relies(before) is not None
        if active and not relied:
            self._rely(write, record)
        elif relied and not (active and relies(record)):
            self._rely_no_more(write, record["id"])
        if active and not was:
            source = _entity("tasks", record["source"])
            for collection in _TARGETS.get(record["kind"], ("tasks",)):
                target = _entity(collection, record["target"])
                if self.log.get_entity(self.instance, target):
                    write.link(
                        f"link:{record['id']}", source, record["kind"], target,
                        epistemic_class="proposed" if record["kind"] == "proposed_for" else "accepted",
                    )
                    return
            raise JethroError("record.missing", f"{record['target']} is the target of {record['id']}")
        if was and not active:
            for row in self._links_of(record["id"], before):
                write.retract(row["assertion_id"])

    def _rely(self, write, record) -> None:
        ends = relies(record)
        if ends is None:
            return
        dependent, prerequisite = ends
        target = _entity("references" if record["kind"] == "rests_on" else "tasks", prerequisite)
        write.link(f"relies:{record['id']}", _entity("tasks", dependent), RELIES, target)

    def _rely_no_more(self, write, relationship_id: str) -> None:
        state = self._state(_entity("relationships", relationship_id))
        record = state["literal"] if state else self._canonical["relationships"].get(relationship_id)
        if record is None:
            return
        for end in (record["source"], record["target"]):
            for row in self.log.query_assertions(
                self.instance, subject_id=_entity("tasks", end), predicate=RELIES, limit=None,
            ).rows:
                if row["assertion_id"].startswith(f"relies:{relationship_id}@"):
                    write.retract(row["assertion_id"])

    def _links_of(self, relationship_id: str, record: dict | None = None) -> list[dict]:
        if record is None:
            state = self._state(_entity("relationships", relationship_id))
            record = state["literal"] if state else self._canonical["relationships"].get(relationship_id)
        if record is None:
            return []
        page = self.log.query_assertions(
            self.instance, subject_id=_entity("tasks", record["source"]), predicate=record["kind"], limit=None,
        )
        return [row for row in page.rows if row["assertion_id"].startswith(f"link:{relationship_id}@")]


class _Change:
    """The writes of one save. Every one names the workspace revision it belongs to."""

    def __init__(self, log, instance: str, revision: int):
        self.log = log
        self.instance = instance
        self.revision = revision
        self.by = {"authority": AUTHORITY, "provenance": {"workspace_revision": revision}}

    def entity(self, entity_id: str, kind: str, payload: dict) -> None:
        held = self.log.get_entity(self.instance, entity_id)
        if held is None or held["payload"] != payload:
            self.log.put_entity(self.instance, entity_id, kind, payload, **self.by)

    def state(self, entity_id: str, record: dict, epistemic_class: str, previous: dict | None) -> None:
        # Zero-padded, so the order of the ids is the order of the states.
        self.log.add_assertion(
            self.instance, f"{entity_id}@{self.revision:012d}", subject_id=entity_id, predicate=STATE,
            literal=record, epistemic_class=epistemic_class,
            supersedes=None if previous is None else previous["assertion_id"], **self.by,
        )

    def link(self, name: str, subject: str, predicate: str, target: str, *, epistemic_class="accepted") -> None:
        self.log.add_assertion(
            self.instance, f"{name}@{self.revision:012d}", subject_id=subject, predicate=predicate,
            object_id=target, epistemic_class=epistemic_class, **self.by,
        )

    def retract(self, assertion_id: str) -> None:
        self.log.retract(self.instance, assertion_id, **self.by)


def _entity(collection: str, record_id: str) -> str:
    return f"{collection}:{record_id}"


def _identifier(entity_id: str) -> str:
    return entity_id.partition(":")[2]


def _combined(first: dict[str, Any], second: dict[str, Any]) -> dict[str, Any]:
    """One patch with the effect of ``first`` and then ``second``."""
    upserts = {name: dict(records) for name, records in (first.get("upserts") or {}).items()}
    deletes = {name: list(keys) for name, keys in (first.get("deletes") or {}).items()}
    for name, records in (second.get("upserts") or {}).items():
        upserts.setdefault(name, {}).update(records)
    for name, keys in (second.get("deletes") or {}).items():
        for key in keys:
            upserts.get(name, {}).pop(key, None)
        deletes.setdefault(name, []).extend(keys)
    events = [*(first.get("events_append") or []), *(second.get("events_append") or [])]
    return {"upserts": upserts, "deletes": deletes, "events_append": events}


def _tirzah():
    try:
        from tirzah.ledger import LedgerError
        from tirzah.record_log import RecordLog
    except ImportError as exc:
        raise JethroError(
            "tirzah.missing",
            "Tirzah's record log is not importable. The local JSON store does not need it.",
        ) from exc
    if not all(hasattr(RecordLog, name) for name in ("reading", "verify", "reach", "changes")):
        raise JethroError(
            "tirzah.contract", "this Tirzah's record log is older than the revision in suppliers.lock.json",
        )
    return LedgerError, RecordLog
