"""Workspace shape and relationship vocabulary.

A task identity is independent of its wording, where it is shown, who has it,
which process realises it, and which projection currently includes it.
Pertinence, commitment, execution and realisation are separate facts.
"""

from __future__ import annotations

import re
import uuid
from typing import Any

SCHEMA = "jethro.workspace.v1"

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
}

PERTINENCE_STATUSES = {"potential", "pertinent", "deferred", "unnecessary"}
BASES = {"stated", "inferred", "recommended"}
COMMITMENT_KINDS = {"proposed_for", "undertaken_by"}


def empty_workspace() -> dict[str, Any]:
    return {
        "schema": SCHEMA,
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
        "events": [],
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
