"""Store each Jethro record as its own Tirzah source.

The experimental consumer defines sources, entities, grounded assertions and
revisions. It does not define a task. This module chooses the tokens ``item``
and ``record`` and the relation names. Tirzah is unchanged by Jethro.

The workspace is not stored as one journal. Each task, participant, intention,
commitment, execution, realisation, event and other record is its own source.
A manifest names the exact source revisions that belong to one workspace
revision. The manifest is published by one source update, so an interrupted
save keeps the previous revision.

``work`` records are not used. Those are pending, claimed or finished jobs.
A task is not a job, and a finished job is not an outcome.

Per-source text stays within 64 KiB. A mapping stays within a small page so
its closure stays within 128. The JSON file cap is Tirzah's, and it is not a
limit on how many records a workspace may hold inside that cap.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from jethro.errors import JethroError
from jethro.model import RELATION_KINDS, SCHEMA, canonical, empty_workspace

ADMIN = "jethro-host"
READER = "jethro-reader"
SCOPE = "jethro"
WORKSPACE_KEY = "src-workspace"
MAX_TEXT_BYTES = 64 * 1024
_CHUNK = 20
_MAPPING_CHUNK = 12
_TOKEN = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,79}")


class TirzahStore:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        self._consumer = _consumer()
        self.engine = self._consumer.open_json(self.path, administrator=ADMIN)

    def load(self) -> dict:
        meta = self._meta()
        if meta is None:
            if self._latest("source", "src-journal") is not None:
                raise JethroError(
                    "tirzah.divergence",
                    "this file is a monolithic journal; it is not an entity workspace",
                )
            return empty_workspace()
        if meta.get("schema") != SCHEMA:
            raise JethroError("tirzah.divergence", "the grounded workspace is not the current Jethro schema")
        workspace = empty_workspace()
        workspace["schema"] = SCHEMA
        workspace["revision"] = int(meta["revision"])
        events = []
        for item in self._manifest_items(meta):
            body = json.loads(self._text_at(item["key"], item["revision"]))
            collection = body["collection"]
            record = body["record"]
            if collection == "events":
                events.append(record)
            else:
                workspace[collection][record["id"]] = record
        events.sort(key=lambda row: (row.get("at") or "", row.get("id") or ""))
        workspace["events"] = events
        return workspace

    def save(self, workspace: dict) -> None:
        if workspace.get("schema") != SCHEMA:
            raise JethroError("store.schema", "the store is not a Jethro workspace")
        records = _records(workspace)
        _check_records(records)
        meta = self._meta()
        current = 0 if meta is None else int(meta["revision"])
        expected = int(workspace.get("revision") or 0)
        if expected != current:
            raise JethroError(
                "store.conflict",
                f"the workspace revision is {current}; this save was based on {expected}",
            )
        if self.engine.revision(ADMIN, SCOPE) == 0:
            self._bootstrap()
        new_revision = current + 1
        included = self._write_records(records)
        manifests = self._write_manifests(included)
        self._write_meta(new_revision, manifests, None if meta is None else meta["_ref"])
        self._sync_graph(records, included, new_revision)
        workspace["revision"] = new_revision

    def source_revisions(self, record_id: str) -> list[dict]:
        """Exact source texts for one record, oldest first."""
        key = _source_key(record_id)
        latest = self._latest("source", key)
        if latest is None:
            raise JethroError("tirzah.divergence", f"no source for {record_id}")
        found = []
        for number in range(1, latest.revision + 1):
            found.append(json.loads(self._text_at(key, number)))
        return found

    def _bootstrap(self) -> None:
        Rule = self._consumer.Rule
        rules = (Rule("described_by", "item", "record"),)
        rules += tuple(Rule(name, "item", "item") for name in RELATION_KINDS)

        def operation(change):
            change.grant(READER, SCOPE, {"read"})
            contract = change.contract("relations", SCOPE, rules)
            change.adopt_contract(SCOPE, contract)

        self._edit([operation])

    def _write_records(self, records: list[dict]) -> list[dict]:
        existing = self._source_texts()
        pending = []
        included = []
        for record in records:
            current = existing.get(record["source_key"])
            if current is not None and current[1] == record["text"]:
                included.append({"key": record["source_key"], "revision": current[0].revision})
                continue
            prior = None if current is None else current[0]
            pending.append((record, prior))
        written = self._write_source_batch(pending)
        for record, _prior in pending:
            included.append({"key": record["source_key"], "revision": written[record["source_key"]].revision})
        included.sort(key=lambda item: item["key"])
        return included

    def _write_manifests(self, included: list[dict]) -> list[dict]:
        documents = _manifest_documents(included)
        existing = self._source_texts()
        pending = []
        pinned = []
        for index, text in enumerate(documents):
            key = f"src-manifest-{index}"
            current = existing.get(key)
            if current is not None and current[1] == text:
                pinned.append({"key": key, "revision": current[0].revision})
                continue
            prior = None if current is None else current[0]
            pending.append(({"source_key": key, "text": text}, prior))
        written = self._write_source_batch(pending)
        for record, _prior in pending:
            pinned.append({"key": record["source_key"], "revision": written[record["source_key"]].revision})
        pinned.sort(key=lambda item: item["key"])
        return pinned

    def _write_meta(self, revision: int, manifests: list[dict], prior) -> None:
        text = canonical({"schema": SCHEMA, "revision": revision, "manifests": manifests})
        if len(text.encode("utf-8")) > MAX_TEXT_BYTES:
            raise JethroError("tirzah.bounds", "the workspace manifest header exceeds 64 KiB")
        self._write_source_batch([({"source_key": WORKSPACE_KEY, "text": text}, prior)])

    def _write_source_batch(self, pending: list[tuple[dict, object]]) -> dict:
        written: dict = {}
        for chunk in _chunks(pending, _CHUNK):
            found: dict = {}

            def operation(change, chunk=chunk, found=found):
                for record, prior in chunk:
                    found[record["source_key"]] = change.source(
                        record["source_key"], SCOPE, record["text"], prior=prior,
                    )

            if chunk:
                self._edit([operation])
                written.update(found)
        return written

    def _sync_graph(self, records: list[dict], included: list[dict], revision: int) -> None:
        by_source = {item["key"]: item["revision"] for item in included}
        entities = {ref.key: ref for ref in self._page("entity")}
        assertions = {}
        for ref in self._page("assertion"):
            record = self.engine.read(ADMIN, ref)
            if record.get("status") == "active":
                assertions[ref.key] = (ref, record)
        entity_ops = []
        for record in records:
            for key, entity_type in ((record["item_key"], "item"), (record["record_key"], "record")):
                if key in entities or any(op[0] == key for op in entity_ops):
                    continue
                entity_ops.append((key, entity_type))
        for chunk in _chunks(entity_ops, _CHUNK):
            def operation(change, chunk=chunk):
                for key, entity_type in chunk:
                    entities[key] = change.entity(key, SCOPE, entity_type)
            if chunk:
                self._edit([operation])
        desired = []
        texts = {record["source_key"]: record["text"] for record in records}
        for record in records:
            source_ref = self._consumer.Ref("source", record["source_key"], by_source[record["source_key"]])
            desired.append({
                "key": record["described_key"],
                "relation": "described_by",
                "subject": record["item_key"],
                "object": record["record_key"],
                "source": source_ref,
                "length": len(record["text"]),
            })
        for record in records:
            if record["collection"] != "relationships":
                continue
            relation = record["body"]
            if relation.get("status") != "active":
                continue
            source_ref = self._consumer.Ref("source", record["source_key"], by_source[record["source_key"]])
            desired.append({
                "key": relation["id"],
                "relation": relation["kind"],
                "subject": relation["source"],
                "object": relation["target"],
                "source": source_ref,
                "length": len(texts[record["source_key"]]),
            })
        keep = {item["key"] for item in desired}
        assertion_refs = []
        pending = []
        for item in desired:
            existing = assertions.get(item["key"])
            if existing is not None:
                ref, record = existing
                grounds = record.get("ground_groups") or []
                ground = grounds[0][0]["ref"] if grounds and grounds[0] else None
                same_ground = ground == [item["source"].kind, item["source"].key, item["source"].revision]
                if record.get("relation") == item["relation"] and same_ground:
                    assertion_refs.append(ref)
                    continue
                prior = ref
            else:
                prior = None
            pending.append((item, prior))
        for chunk in _chunks(pending, _CHUNK):
            found: dict = {}

            def operation(change, chunk=chunk, found=found):
                for item, prior in chunk:
                    span = self._consumer.Span(item["source"], 0, item["length"])
                    found[item["key"]] = change.assertion(
                        item["key"],
                        SCOPE,
                        item["relation"],
                        entities[item["subject"]],
                        entities[item["object"]],
                        ((span,),),
                        prior=prior,
                    )

            if chunk:
                self._edit([operation])
                assertion_refs.extend(found[item["key"]] for item, _prior in chunk)
        retire = [ref for key, (ref, _record) in assertions.items() if key not in keep]
        for chunk in _chunks(retire, _CHUNK):
            def operation(change, chunk=chunk):
                for ref in chunk:
                    change.retire_assertion(ref)
            if chunk:
                self._edit([operation])
        self._select_pages(assertion_refs, revision)

    def _select_pages(self, assertion_refs: list, revision: int) -> None:
        if not assertion_refs:
            return
        pages = list(_chunks(assertion_refs, _MAPPING_CHUNK))
        last = None
        for index, page in enumerate(pages):
            # Mappings are not a discoverable kind. A new key needs no prior.
            key = f"view-{revision}-{index}"
            holder: dict = {}

            def operation(change, key=key, page=page, holder=holder):
                holder["ref"] = change.mapping(key, SCOPE, tuple(page))

            self._edit([operation])
            last = holder["ref"]
        if last is None:
            return

        def select(change, last=last):
            change.select(SCOPE, last)

        self._edit([select])

    def _meta(self):
        ref = self._latest("source", WORKSPACE_KEY)
        if ref is None:
            return None
        body = json.loads(self.engine.read(ADMIN, ref)["text"])
        body["_ref"] = ref
        return body

    def _manifest_items(self, meta: dict) -> list[dict]:
        items = []
        for pinned in meta.get("manifests") or []:
            body = json.loads(self._text_at(pinned["key"], pinned["revision"]))
            items.extend(body["items"])
        return items

    def _text_at(self, key: str, revision: int) -> str:
        ref = self._consumer.Ref("source", key, revision)
        try:
            return self.engine.read(ADMIN, ref)["text"]
        except self._consumer.Unavailable as exc:
            raise JethroError("tirzah.divergence", f"source {key} revision {revision} is missing") from exc

    def _source_texts(self) -> dict:
        found = {}
        for ref in self._page("source"):
            found[ref.key] = (ref, self.engine.read(ADMIN, ref)["text"])
        return found

    def _page(self, kind: str) -> list:
        found = []
        after = None
        while True:
            page = self.engine.page_latest(ADMIN, SCOPE, kind, limit=32, after=after)
            found.extend(page["refs"])
            after = page["next"]
            if not after:
                return found

    def _latest(self, kind: str, key: str):
        try:
            return self.engine.latest(ADMIN, SCOPE, kind, key)
        except self._consumer.Unavailable:
            return None

    def _edit(self, operations: list) -> None:
        try:
            with self.engine.edit(ADMIN, self.engine.revision(ADMIN, SCOPE)) as change:
                for operation in operations:
                    operation(change)
        except self._consumer.Conflict as exc:
            raise JethroError("store.conflict", "the semantic store revision changed during the save") from exc
        except self._consumer.Bounds as exc:
            raise JethroError("tirzah.bounds", str(exc)) from exc
        except self._consumer.ContractViolation as exc:
            raise JethroError("tirzah.divergence", str(exc)) from exc


def _records(workspace: dict) -> list[dict]:
    found = []
    for collection, records in workspace.items():
        if not isinstance(records, dict):
            continue
        for key, record in records.items():
            found.append(_record(collection, record.get("id") or key, record))
    for record in workspace.get("events") or []:
        found.append(_record("events", record["id"], record))
    return found


def _record(collection: str, record_id: str, record: dict) -> dict:
    text = canonical({"collection": collection, "record": record})
    return {
        "collection": collection,
        "id": record_id,
        "body": record,
        "text": text,
        "source_key": _source_key(record_id),
        "item_key": _token(record_id, "item"),
        "record_key": _prefixed("rec-", record_id),
        "described_key": _prefixed("d-", record_id),
    }


def _check_records(records: list[dict]) -> None:
    for record in records:
        if len(record["text"].encode("utf-8")) > MAX_TEXT_BYTES:
            raise JethroError(
                "tirzah.bounds",
                f"{record['id']} exceeds the experimental 64 KiB source limit",
            )


def _source_key(record_id: str) -> str:
    return _prefixed("src-", record_id)


def _prefixed(prefix: str, record_id: str) -> str:
    return _token(prefix + record_id, record_id)


def _token(value: str, label: str) -> str:
    if _TOKEN.fullmatch(value) is None:
        raise JethroError(
            "tirzah.bounds",
            f"{label} does not fit a Tirzah key of 80 letters, digits, '_' or '-'",
        )
    return value


def _manifest_documents(items: list[dict]) -> list[str]:
    documents = []
    batch: list[dict] = []
    for item in items:
        trial = [*batch, item]
        text = canonical({"items": trial})
        if len(text.encode("utf-8")) > 60 * 1024 and batch:
            documents.append(canonical({"items": batch}))
            batch = [item]
        else:
            batch = trial
    if batch or not documents:
        documents.append(canonical({"items": batch}))
    return documents


def _chunks(items: list, size: int):
    for start in range(0, len(items), size):
        yield items[start:start + size]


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
