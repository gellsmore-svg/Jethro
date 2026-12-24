"""Machine-readable shapes a navigator or Abigail can consume.

These dictionaries describe the public JSON. They are not a second task model.
"""

from __future__ import annotations

SCHEMA_VERSION = "jethro.public.v2"

NAVIGATION_FIELDS = (
    "schema",
    "task",
    "purpose",
    "participants",
    "contributions",
    "related_tasks",
    "realising_process",
    "dependencies",
    "enabling",
    "pertinence",
    "standing",
    "executions",
    "actionability",
    "history",
    "historical_outcomes",
    "succession",
    "conditions",
    "dependency_dissonance",
    "evidence",
    "arose_from",
)

PROJECTION_FIELDS = ("schema", "view", "participant", "intent", "circumstances", "items")

VIEWS = (
    "pertinent",
    "proposed",
    "undertaken",
    "intent",
    "shared",
    "involved",
    "actionable",
    "attention",
    "ready",
    "in_progress",
    "waiting",
    "deferred",
    "reconsideration",
    "unnecessary",
    "superseded",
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
            "Pertinence is resolved for the requested participant, intent and circumstances.",
            "An assessment for one context does not answer a different context.",
            "distinctions.inferred_potential, recommendation and established_commitment are independent flags.",
            "shared is a commitment by at least two participants. involved includes recommendations.",
            "standing.labels may contain more than one aspect. There is no single state machine.",
            "A blocking enables relationship blocks the task that is enabled.",
            "A process run recorded as evidence does not set actionability or realisation.",
            "Current outcome standing is separate from historical realisation.",
            "Dates are not required. created_at on a task is provenance, not a deadline.",
            "Qualitative respects may use intentionality, consequentiality, dissonance, substantiation and discriminating_potential. They are not scores.",
        ],
    }


def missing_navigation_fields(card: dict) -> list[str]:
    return [field for field in NAVIGATION_FIELDS if field not in card]
