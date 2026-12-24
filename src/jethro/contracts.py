"""Machine-readable shapes a navigator or Abigail can consume.

These dictionaries describe the public JSON. They are not a second task model.
"""

from __future__ import annotations

SCHEMA_VERSION = "jethro.public.v1"

NAVIGATION_FIELDS = (
    "schema",
    "task",
    "purpose",
    "participants",
    "related_tasks",
    "realising_process",
    "dependencies",
    "enabling",
    "pertinence",
    "actionability",
    "history",
    "evidence",
    "arose_from",
)

PROJECTION_FIELDS = ("schema", "view", "participant", "intent", "items")

VIEWS = (
    "pertinent",
    "proposed",
    "undertaken",
    "intent",
    "shared",
    "actionable",
    "waiting",
    "deferred",
    "unnecessary",
    "recent",
)


def public_contract() -> dict:
    return {
        "schema": SCHEMA_VERSION,
        "views": list(VIEWS),
        "navigation_fields": list(NAVIGATION_FIELDS),
        "projection_fields": list(PROJECTION_FIELDS),
        "notes": [
            "A projection item is an existing task identity plus the reasons it appears.",
            "distinctions.inferred_potential, recommendation and established_commitment are independent flags.",
            "A process run recorded as evidence does not set actionability or realisation.",
            "Dates are not required. created_at on a task is provenance, not a deadline.",
        ],
    }


def missing_navigation_fields(card: dict) -> list[str]:
    return [field for field in NAVIGATION_FIELDS if field not in card]
