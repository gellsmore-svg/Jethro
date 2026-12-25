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
    "realising_processes",
    "dependencies",
    "enabling",
    "pertinence",
    "standing",
    "executions",
    "actionability",
    "history",
    "historical_outcomes",
    "history_total",
    "historical_outcomes_total",
    "realisation",
    "reconsiderations",
    "affects",
    "succession",
    "conditions",
    "dependency_dissonance",
    "evidence",
    "arose_from",
)

EXPLANATION_FIELDS = (
    "schema",
    "task_id",
    "statement",
    "context",
    "why_it_exists",
    "whose_intent",
    "why_pertinent_now",
    "to_whom",
    "undertaken_by",
    "recommended_to",
    "happening_now",
    "preventing_progress",
    "realisation",
    "what_changed",
    "being_reconsidered",
    "may_affect",
)

# What a digital participant or a navigator needs, and the Engine methods that do it.
# ``asserts`` is what the call records. Anything it does not say is not implied.
CAPABILITIES = (
    ("discover_tasks", ("project",), None),
    ("navigate_tasks", ("navigate", "explain", "traverse", "dependencies", "history", "realisation"), None),
    ("establish_task", ("add_task", "relate", "set_pertinence", "batch"),
     "The task exists on the stated basis. Nobody has undertaken it."),
    ("recommend_task", ("propose_for",), "A recommendation. It is not that participant's commitment."),
    ("undertake_task", ("undertake", "release", "begin", "pause", "resume"),
     "This participant's own commitment and execution. A digital mind records only its own."),
    ("record_evidence", ("record_process_run", "record_realisation"),
     "A process run is evidence. Only record_realisation says that the outcome holds."),
    ("reconsider_task", ("reconsider", "reopen", "confirm", "add_condition", "apply_event"),
     "A realisation may no longer suffice in a context. The realisation stays recorded."),
    ("continue_work", ("succeed", "supersede", "define_recurrence", "spawn_instance"),
     "A genuinely different task. Reconsideration never creates one by itself."),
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
        "explanation_fields": list(EXPLANATION_FIELDS),
        "capabilities": [
            {"name": name, "operations": list(operations), "asserts": asserts}
            for name, operations, asserts in CAPABILITIES
        ],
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
            "Reconsideration is contextual. It is not invalidation, and it names its reason, origin and path.",
            "A save based on an older revision raises store.conflict. Read again and repeat the operation.",
            "apply_event with a delivery_id is applied once, however often it is delivered.",
            "Dates are not required. created_at on a task is provenance, not a deadline.",
            "Qualitative respects may use intentionality, consequentiality, dissonance, substantiation and discriminating_potential. They are not scores.",
        ],
    }


def missing_navigation_fields(card: dict) -> list[str]:
    return [field for field in NAVIGATION_FIELDS if field not in card]
