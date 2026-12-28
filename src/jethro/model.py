"""Workspace shape and relationship vocabulary.

A task identity is independent of its wording, where it is shown, who has it,
which process realises it, and which projection currently includes it.
Pertinence, commitment, execution and realisation are separate facts.
"""

from __future__ import annotations

import hashlib
import re
import uuid
from typing import Any

SCHEMA = "jethro.workspace.v5"
EARLIER_SCHEMAS = ("jethro.workspace.v1", "jethro.workspace.v2", "jethro.workspace.v3", "jethro.workspace.v4")
ACCEPTED_SCHEMAS = {SCHEMA, *EARLIER_SCHEMAS}

# Identifiers stay inside the token Tirzah's experimental consumer accepts,
# so the same id can be an entity key without renaming.
ID_TOKEN = re.compile(r"[A-Za-z][A-Za-z0-9_-]{0,79}")

# family, structural, default blocking
# structural means the relationship is part of how the work is built.
# blocking means a projection withholds action until the target is realised.
RELATION_KINDS: dict[str, tuple[str, bool, bool]] = {
    "depends_on": ("dependency", True, True),
    "enables": ("dependency", True, False),
    "part_of": ("composition", True, False),
    "conditional_branch": ("process_structure", False, False),
    "iterates_with": ("process_structure", False, False),
    "serves_intent": ("purpose", False, False),
    "contributes_to_outcome": ("purpose", False, False),
    "arises_from": ("purpose", False, False),
    "proposed_for": ("commitment", False, False),
    "undertaken_by": ("commitment", False, False),
    "realised_by": ("realisation", False, False),
    "evidenced_by": ("realisation", False, False),
    "becomes_pertinent_when": ("pertinence", False, False),
    "reopens_when": ("pertinence", False, False),
    "succeeds": ("succession", False, False),
    "instance_of": ("recurrence", False, False),
    "contributes_as": ("commitment", False, False),
    # To something another component owns. The outcome relies on it, or merely concerns it.
    "rests_on": ("reliance", False, False),
    "about": ("reference", False, False),
    # Whether two tasks are one. Only a judgement says so, and never their wording.
    "may_be_same_as": ("identity", False, False),
    "same_as": ("identity", False, False),
    "distinct_from": ("identity", False, False),
    # A judgement that one task matters before another in some context, with its reasons. See ``jethro.priority``.
    "goes_before": ("priority", False, False),
}

# Abigail's accepted qualitative pertinence dimensions. Values are phrases.
# Jethro does not score them and does not require them.
RESPECTS = (
    "intentionality",
    "consequentiality",
    "dissonance",
    "substantiation",
    "discriminating_potential",
)
CONTRIBUTIONS = ("complementary", "collaborative", "verification", "delegated", "process")
# ``uncertain``: a result was judged sufficient, and nobody has said whether that holds for this intent.
OUTCOME_STANDINGS = ("open", "realised", "uncertain", "under_reconsideration", "superseded")

# Whether a dependent's outcome relies on the prerequisite's outcome, or only
# waits for it to happen first. Unstated means the outcome is relied on.
RELIANCES = {"outcome", "order_only"}
RECONSIDERATION_STATUSES = ("pertinent", "answered", "confirmed", "withdrawn")

PERTINENCE_STATUSES = {"potential", "pertinent", "deferred", "unnecessary"}
BASES = {"stated", "inferred", "recommended"}
COMMITMENT_KINDS = {"proposed_for", "undertaken_by"}


def empty_workspace() -> dict[str, Any]:
    return {
        "schema": SCHEMA,
        "revision": 0,
        "tasks": {},
        "participants": {},
        "intents": {},
        "outcomes": {},
        "circumstances": {},
        "results": {},
        "relationships": {},
        "pertinences": {},
        "executions": {},
        "realisations": {},
        "conditions": {},
        "definitions": {},
        "runs": {},
        "recurrences": {},
        "deliveries": {},
        "dissonances": {},
        "reconsiderations": {},
        "grounds": {},
        "references": {},
        "known_revisions": {},
        "instances": {},
        "feeds": {},
        "archives": {},
        "events": [],
    }


def standing_id(task_id: str) -> str:
    """The identity of a task's realisation. It is not the task's identity."""
    return _derived_id("rlz", task_id)


def contextual_id(task_id: str, scope: str) -> str:
    """The identity of a task's realisation in one context. ``*`` is the task's own."""
    if scope == "*":
        return standing_id(task_id)
    return f"rlz-{hashlib.sha256(f'{task_id}|{scope}'.encode('utf-8')).hexdigest()[:16]}"


def realisation_key(record: dict[str, Any]) -> str:
    """Where a realisation is kept: by task, or by its own id when it holds in one context only."""
    return record["task_id"] if (record.get("scope") or "*") == "*" else record["id"]


def no_context() -> dict[str, Any]:
    return {"participant": None, "intent": None, "circumstances": []}


def _derived_id(prefix: str, record_id: str) -> str:
    candidate = f"{prefix}-{record_id}"
    if ID_TOKEN.fullmatch(candidate):
        return candidate
    return f"{prefix}-{hashlib.sha256(record_id.encode('utf-8')).hexdigest()[:16]}"


def canonical_scope(context: dict[str, Any]) -> str:
    """A stable scope string. A single participant or intent keeps its own id."""
    participant = context.get("participant")
    intent = context.get("intent")
    circumstances = list(context.get("circumstances") or [])
    if not participant and not intent and not circumstances:
        return "*"
    if participant and not intent and not circumstances:
        return participant
    if intent and not participant and not circumstances:
        return intent
    parts = []
    if participant:
        parts.append(f"participant:{participant}")
    if intent:
        parts.append(f"intent:{intent}")
    if circumstances:
        parts.append("circumstances:" + "+".join(circumstances))
    return "|".join(parts)


def migrate_workspace(data: dict[str, Any]) -> dict[str, Any]:
    """Read a workspace of any earlier version. A current workspace is returned as it is.

    0.1 and 0.2 kept a growing history inside each realisation and execution.
    That record is moved, unchanged, into ``archives``, and the current record
    keeps only its present state. Later history is the independent events.
    Earlier events are left exactly as they were written.
    """
    blank = empty_workspace()
    for key, value in blank.items():
        data.setdefault(key, value)
    data["revision"] = int(data["revision"] or 0)
    if data["schema"] == SCHEMA:
        return data
    if data["schema"] == EARLIER_SCHEMAS[3]:
        return _from_v4(data)
    if data["schema"] == EARLIER_SCHEMAS[2]:
        return _from_v4(_from_v3(data))
    if data["schema"] == EARLIER_SCHEMAS[0]:
        executions = {}
        for key, record in data["executions"].items():
            row = {"contribution": None, "purpose": None, "redundancy": None, "task_id": key, **record}
            if row.get("id") in {None, key}:
                row["id"] = _derived_id("exec", key)
            if row.get("status") == "begun":
                row["status"] = "in_progress"
            executions[row["id"]] = row
        data["executions"] = executions
    for key, row in list(data["executions"].items()):
        if row.get("history"):
            _archive(data, "executions", row["id"], row["task_id"], row)
        data["executions"][key] = {name: value for name, value in row.items() if name != "history"}
    for key, row in list(data["realisations"].items()):
        task_id = row.get("task_id") or key
        record_id = standing_id(task_id)
        _archive(data, "realisations", record_id, task_id, row)
        evidence = list(row.get("evidence_ids") or [])
        realised = sum(1 for entry in row.get("history") or [] if entry.get("status") == "realised")
        data["realisations"][key] = {
            "id": record_id,
            "task_id": task_id,
            "status": row.get("status") or "open",
            "because": row.get("because") or "",
            "at": row.get("at"),
            "evidence_id": evidence[-1] if evidence else None,
            "realised_count": realised or int(row.get("status") == "realised"),
        }
    return _from_v4(_from_v3(data))


def _from_v3(data: dict[str, Any]) -> dict[str, Any]:
    """0.3 kept one reason and one list of evidence in each notice, and one standing for a task.

    The reason and evidence become a ground that notices refer to, so later
    evidence can join it. The standing becomes the one that holds in no
    particular context. Notices that 0.3 closed stay closed.
    """
    for row in data["realisations"].values():
        row.setdefault("scope", "*")
        row.setdefault("context", no_context())
        row.setdefault("contextual", [])
        row.setdefault("holds_everywhere_because", None)
    episodes: dict[str, dict[tuple, dict]] = {}
    for note in sorted(data["reconsiderations"].values(), key=lambda row: (row["at"] or "", row["id"])):
        if "from_ground" in note:
            continue
        because, evidence = note.pop("because"), note.pop("evidence", None) or []
        held = episodes.setdefault(note["episode"], {})
        ground = held.get((because, tuple(evidence)))
        if ground is None:
            ground = held[(because, tuple(evidence))] = {
                "id": _derived_id("gnd", note["id"]), "episode": note["episode"], "position": len(held) + 1,
                "origin_task_id": note["origin_task_id"], "origin_reference_id": None,
                "scope": note["scope"], "context": note["context"],
                "because": because, "evidence": evidence, "delivery_id": None, "at": note["at"],
            }
            data["grounds"][ground["id"]] = ground
        note.update({
            "origin_reference_id": None, "ground_id": ground["id"], "from_ground": ground["position"],
            "through_ground": None, "settlements": [],
        })
    for note in data["reconsiderations"].values():
        if note["status"] != "pertinent" and note["through_ground"] is None:
            note["through_ground"] = len(episodes[note["episode"]])
    return data


def _from_v4(data: dict[str, Any]) -> dict[str, Any]:
    """0.4 kept one revision for each reference, moved by whichever notification came last.

    Every revision that its events, links and grounds mention becomes a known
    revision. Their order was never stated, so where there are several the
    current one is marked as not known. Nothing guesses it, and
    ``Engine.state_history`` can say it.
    """
    from jethro.refs import RevisionOrder, read_ref

    revised: dict[str, int] = {}
    seen: dict[str, dict[str, dict]] = {}
    for event in data["events"]:
        after = event.get("after") or {}
        if event["kind"] == "statement_revised":
            revised[event["task_id"]] = revised.get(event["task_id"], 0) + 1
        elif event["kind"] == "reference_changed" and after.get("revision"):
            seen.setdefault(after["id"], {}).setdefault(after["revision"], {
                "basis": "reported", "because": event["reason"], "at": event["at"]})
    for task_id, task in data["tasks"].items():
        task.setdefault("revision", 1 + revised.get(task_id, 0))
    for record_id, record in data["references"].items():
        if "owner" not in record:
            continue
        ref = read_ref({key: record[key] for key in ("owner", "kind", "identifier", "revision")})
        held: dict[str, dict] = {}
        for rel in sorted(data["relationships"].values(), key=lambda row: (row["at"] or "", row["id"])):
            relied_on = (rel.get("detail") or {}).get("revision") if rel["target"] == record_id else None
            if relied_on and relied_on not in held:
                held[relied_on] = {"basis": "relied_on", "because": rel["reason"], "at": rel["at"]}
        held.update(seen.get(record_id, {}))
        if ref.revision and ref.revision not in held:
            held[ref.revision] = {"basis": "relied_on", "because": "Held by 0.4.", "at": record["at"]}
        rows = sorted(held.items(), key=lambda item: item[1]["at"] or "")
        for position, (revision, row) in enumerate(rows, start=1):
            row_id = _derived_id("rev", f"{record_id}-{position}")
            data["known_revisions"][row_id] = {
                "id": row_id, "reference_id": record_id, "position": position, "revision": revision, "order": [],
                "evidence": [], "delivery_id": None, **row,
            }
        data["references"][record_id] = record = {
            "id": record_id, "authority": ref.authority, "instance": ref.instance, "kind": ref.kind,
            "identifier": ref.identifier, "counted": False, "gone": False,
            "label": record.get("label") or "", "at": record["at"],
        }
        record.update(RevisionOrder(record, data["known_revisions"].values()).standing())
    for note in data["reconsiderations"].values():
        note.setdefault("not_for", [])
        for row in note["settlements"]:
            row.setdefault("only", None)
            row.setdefault("holds_everywhere_because", None)
    data["schema"] = SCHEMA
    return data


def _archive(data: dict[str, Any], collection: str, record_id: str, task_id: str, row: dict) -> None:
    archive_id = _derived_id("arc", record_id)
    data["archives"][archive_id] = {
        "id": archive_id,
        "collection": collection,
        "record_id": record_id,
        "task_id": task_id,
        "schema": data["schema"],
        "record": row,
    }


def new_id(prefix: str) -> str:
    if not prefix or not prefix[0].isalpha():
        raise ValueError("id prefix must start with a letter")
    return f"{prefix}-{uuid.uuid4().hex[:16]}"


def check_id(value: str) -> str:
    if not isinstance(value, str) or ID_TOKEN.fullmatch(value) is None:
        raise ValueError(
            "id must start with a letter and contain only letters, digits, '_' and '-'"
        )
    return value


def canonical(value: Any) -> str:
    import json

    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
