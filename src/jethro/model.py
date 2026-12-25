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

SCHEMA = "jethro.workspace.v3"
PREVIOUS_SCHEMA = "jethro.workspace.v2"
LEGACY_SCHEMA = "jethro.workspace.v1"
ACCEPTED_SCHEMAS = {SCHEMA, PREVIOUS_SCHEMA, LEGACY_SCHEMA}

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
OUTCOME_STANDINGS = ("open", "realised", "under_reconsideration", "superseded")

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
        "archives": {},
        "events": [],
    }


def standing_id(task_id: str) -> str:
    """The identity of a task's realisation. It is not the task's identity."""
    return _derived_id("rlz", task_id)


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
    """Read a 0.1 or 0.2 workspace. A current workspace is returned as it is.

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
    if data["schema"] == LEGACY_SCHEMA:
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
