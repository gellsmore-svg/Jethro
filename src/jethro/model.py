"""Workspace shape and relationship vocabulary.

A task identity is independent of its wording, where it is shown, who has it,
which process realises it, and which projection currently includes it.
Pertinence, commitment, execution and realisation are separate facts.
"""

from __future__ import annotations

import re
import uuid
from typing import Any

SCHEMA = "jethro.workspace.v2"
LEGACY_SCHEMA = "jethro.workspace.v1"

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
        "events": [],
    }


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
    """Read a 0.1 workspace. Execution records gain their own identities."""
    if data.get("schema") == LEGACY_SCHEMA:
        migrated = {}
        for key, record in (data.get("executions") or {}).items():
            row = dict(record)
            row.setdefault("task_id", key)
            if "id" not in row or row["id"] == key:
                row["id"] = f"exec-{key}"
            if row.get("status") == "begun":
                row["status"] = "in_progress"
            row.setdefault("history", [])
            row.setdefault("contribution", None)
            row.setdefault("purpose", None)
            migrated[row["id"]] = row
        data["executions"] = migrated
        data["schema"] = SCHEMA
    blank = empty_workspace()
    for key, value in blank.items():
        if key not in data:
            data[key] = [] if isinstance(value, list) else ({} if isinstance(value, dict) else value)
    data.setdefault("revision", 0)
    return data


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
