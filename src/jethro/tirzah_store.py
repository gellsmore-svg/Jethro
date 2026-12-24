"""Store a workspace in Tirzah's experimental semantic consumer.

The consumer defines entities, grounded assertions and revisions. It does not
define a task. This module chooses the tokens ``item`` and ``record`` and the
relation names. Tirzah is unchanged.

``work`` records are not used. Those are pending, claimed or finished jobs.
A task is not a job, and a finished job is not an outcome.

Limits of the experimental contract, observed rather than invented: a source
is at most 64 KiB, a mapping holds at most 32 assertions, and a transaction
holds at most 32 operations. The local JSON store has none of those limits.
"""

from __future__ import annotations

import json
from pathlib import Path

from jethro.errors import JethroError
from jethro.model import RELATION_KINDS, SCHEMA, canonical, empty_workspace

ADMIN = "jethro-host"
READER = "jethro-reader"
SCOPE = "jethro"
_COLLECTIONS = (
    "tasks", "participants", "intents", "outcomes", "circumstances", "results", "definitions",
)
_ITEM_RELATIONS = tuple(RELATION_KINDS)


class TirzahStore:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        self._consumer = _consumer()
        self.engine = self._consumer.open_json(self.path, administrator=ADMIN)

    def load(self) -> dict:
        view = self._view()
        if view is None:
            return empty_workspace()
        workspace = json.loads(_journal_text(view))
        if workspace.get("schema") != SCHEMA:
            raise JethroError("tirzah.divergence", "the grounded journal is not a Jethro workspace")
        _agree(view, workspace)
        return workspace

    def save(self, workspace: dict) -> None:
        if workspace.get("schema") != SCHEMA:
            raise JethroError("store.schema", "the store is not a Jethro workspace")
        journal = canonical(workspace)
        if len(journal.encode("utf-8")) > 64 * 1024:
            raise JethroError(
                "tirzah.bounds",
                "the workspace exceeds the experimental 64 KiB source limit; use the local JSON store",
            )
        if self.engine.revision(ADMIN, SCOPE) == 0:
            self._bootstrap()
        bodies = _bodies(workspace, journal)
        relations = _relations(workspace, set(bodies))
        desired = _desired(bodies, relations)
        if len(desired) > 32:
            raise JethroError(
                "tirzah.bounds",
                "this workspace needs more than 32 assertions, the experimental mapping limit; use the local JSON store",
            )
        index = _index(self._view())
        source_refs = self._write_sources(desired, index)
        assertion_refs = self._write_assertions(desired, index, source_refs)
        self._retire_missing(desired, index)
        self._select(assertion_refs, index.mapping)

    def _bootstrap(self) -> None:
        Rule = self._consumer.Rule
        rules = (Rule("described_by", "item", "record"),)
        rules += tuple(Rule(name, "item", "item") for name in _ITEM_RELATIONS)
        with self.engine.edit(ADMIN, self.engine.revision(ADMIN, SCOPE)) as change:
            change.grant(READER, SCOPE, {"read"})
            contract = change.contract("relations", SCOPE, rules)
            change.adopt_contract(SCOPE, contract)

    def _view(self):
        try:
            return self.engine.active(ADMIN, SCOPE)
        except self._consumer.Unavailable:
            return None

    def _flush(self, operations: list) -> None:
        chunk: list = []
        for operation in operations:
            chunk.append(operation)
            if len(chunk) == 20:
                self._run(chunk)
                chunk = []
        if chunk:
            self._run(chunk)

    def _run(self, operations: list) -> None:
        with self.engine.edit(ADMIN, self.engine.revision(ADMIN, SCOPE)) as change:
            for operation in operations:
                operation(change)

    def _write_sources(self, desired: list[dict], index) -> dict:
        refs = dict(index.sources)
        pending = []

        def queue(key, text, prior):
            def operation(change, key=key, text=text, prior=prior):
                refs[key] = (change.source(key, SCOPE, text, prior=prior), text)
            pending.append(operation)

        for item in desired:
            current = index.sources.get(item["source_key"])
            if current is None:
                queue(item["source_key"], item["text"], None)
            elif current[1] != item["text"]:
                queue(item["source_key"], item["text"], current[0])
        entity_ops = []
        for item in desired:
            for key, entity_type in ((item["subject"], "item"), (item["object"], "record" if item["relation"] == "described_by" else "item")):
                if key in index.entities:
                    continue
                if any(getattr(op, "entity_key", None) == key for op in entity_ops):
                    continue

                def operation(change, key=key, entity_type=entity_type):
                    index.entities[key] = change.entity(key, SCOPE, entity_type)
                operation.entity_key = key
                entity_ops.append(operation)
        self._flush([*entity_ops, *pending])
        return refs

    def _write_assertions(self, desired, index, source_refs) -> list:
        refs = []
        pending = []
        for item in desired:
            source_ref = source_refs[item["source_key"]][0]
            span = self._consumer.Span(source_ref, 0, len(item["text"]))
            subject = index.entities[item["subject"]]
            obj = index.entities[item["object"]]
            existing = index.assertions.get(item["key"])
            if existing and existing["source"] == source_ref and existing["relation"] == item["relation"]:
                refs.append(existing["ref"])
                continue

            def operation(change, item=item, subject=subject, obj=obj, span=span, existing=existing):
                prior = None if existing is None else existing["ref"]
                created = change.assertion(
                    item["key"], SCOPE, item["relation"], subject, obj, ((span,),), prior=prior,
                )
                refs.append(created)
            pending.append(operation)
        self._flush(pending)
        return refs

    def _retire_missing(self, desired, index) -> None:
        keep = {item["key"] for item in desired}
        pending = []
        for key, existing in index.assertions.items():
            if key in keep:
                continue

            def operation(change, ref=existing["ref"]):
                change.retire_assertion(ref)
            pending.append(operation)
        self._flush(pending)

    def _select(self, assertion_refs: list, previous) -> None:
        if previous is not None and _same_refs(previous["assertions"], assertion_refs):
            return
        holder: dict = {}

        def operation(change, previous=previous):
            prior = None if previous is None else self._consumer.Ref(*previous["mapping"])
            holder["ref"] = change.mapping("current-view", SCOPE, tuple(assertion_refs), prior=prior)
            change.select(SCOPE, holder["ref"])
        self._run([operation])


def _bodies(workspace: dict, journal: str) -> dict[str, str]:
    bodies = {"journal": journal}
    for collection in _COLLECTIONS:
        for key, record in workspace[collection].items():
            bodies[key] = canonical({"collection": collection, "record": record})
    return bodies


def _relations(workspace: dict, item_ids: set[str]) -> list[dict]:
    found = []
    for rel in workspace["relationships"].values():
        if rel["status"] != "active":
            continue
        if rel["source"] in item_ids and rel["target"] in item_ids:
            found.append(rel)
    return found


def _desired(bodies: dict[str, str], relations: list[dict]) -> list[dict]:
    rows = []
    for key, text in bodies.items():
        rows.append({
            "key": f"via-{key}",
            "relation": "described_by",
            "subject": key,
            "object": f"rec-{key}",
            "source_key": f"src-{key}",
            "text": text,
        })
    for rel in relations:
        text = canonical({
            "reason": rel["reason"],
            "family": rel["family"],
            "blocking": rel["blocking"],
            "detail": rel["detail"],
        })
        rows.append({
            "key": rel["id"],
            "relation": rel["kind"],
            "subject": rel["source"],
            "object": rel["target"],
            "source_key": f"src-{rel['id']}",
            "text": text,
        })
    return rows


class _Index:
    def __init__(self):
        self.entities: dict = {}
        self.sources: dict = {}
        self.assertions: dict = {}
        self.mapping = None


def _index(view) -> _Index:
    index = _Index()
    if view is None:
        return index
    index.mapping = {"mapping": view["mapping"], "assertions": view["assertions"]}
    records = {tuple(record["ref"]): record for record in view["records"] if record.get("ref")}
    for record in records.values():
        kind, key, revision = record["ref"]
        if kind == "entity":
            index.entities[key] = _ref(record["ref"])
        elif kind == "source":
            index.sources[key] = (_ref(record["ref"]), record["text"])
    for record in records.values():
        if record["ref"][0] != "assertion" or record.get("status") != "active":
            continue
        ground = record["ground_groups"][0][0]
        source = _ref(ground["ref"])
        index.assertions[record["ref"][1]] = {
            "ref": _ref(record["ref"]),
            "relation": record["relation"],
            "source": source,
        }
    return index


def _journal_text(view) -> str:
    for record in view["records"]:
        ref = record.get("ref") or []
        if ref and ref[0] == "source" and ref[1] == "src-journal":
            return record["text"]
    raise JethroError("tirzah.divergence", "the selected mapping has no grounded journal")


def _agree(view, workspace: dict) -> None:
    if view.get("status") == "partial":
        raise JethroError("tirzah.bounds", "Tirzah returned a partial mapping; the local JSON store is unbounded")
    entities = {
        record["ref"][1]
        for record in view["records"]
        if record.get("ref") and record["ref"][0] == "entity" and record.get("type") == "item"
    }
    missing = [task_id for task_id in workspace["tasks"] if task_id not in entities]
    if missing:
        raise JethroError("tirzah.divergence", "task entities missing from the semantic graph: " + ", ".join(missing))
    assertions = [
        record for record in view["records"]
        if record.get("ref") and record["ref"][0] == "assertion" and record.get("status") == "active"
    ]
    for rel in _relations(workspace, entities):
        if not any(
            record["relation"] == rel["kind"]
            and record["subject"][1] == rel["source"]
            and record["object"][1] == rel["target"]
            for record in assertions
        ):
            raise JethroError("tirzah.divergence", f"relationship {rel['id']} is missing from the semantic graph")


def _same_refs(pinned, refs) -> bool:
    current = {(ref.kind, ref.key, ref.revision) for ref in refs}
    previous = {(item[0], item[1], item[2]) for item in pinned}
    return current == previous


def _ref(value):
    from tirzah.experimental.consumer import Ref
    return Ref(*value)


def _consumer():
    try:
        from tirzah.experimental import consumer
    except ImportError as exc:
        raise JethroError(
            "tirzah.missing",
            "Tirzah's experimental consumer is not importable. The local JSON store does not need it.",
        ) from exc
    if getattr(consumer, "API_VERSION", None) != 1:
        raise JethroError("tirzah.contract", "Jethro speaks experimental consumer API_VERSION 1 only")
    return consumer
