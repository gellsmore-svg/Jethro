"""Machine-readable shapes a navigator or Abigail can consume.

These dictionaries describe the public JSON. They are not a second task model.
"""

from __future__ import annotations

SCHEMA_VERSION = "jethro.public.v3"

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
    "aspects",
    "by_intent",
    "factors",
    "references",
    "sufficiency",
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
    "ref",
    "statement",
    "context",
    "why_it_exists",
    "whose_intent",
    "why_pertinent_now",
    "for_each_intent",
    "relative_priority",
    "rests_on",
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
    ("discover_tasks", ("project", "compare"), None),
    ("navigate_tasks", ("get_task", "navigate", "explain", "traverse", "dependencies", "history", "realisation"), None),
    ("establish_people_and_purposes", ("add_participant", "add_intent", "add_outcome", "add_circumstance"), None),
    ("establish_task", ("add_task", "revise_statement", "relate", "retire_relationship", "set_pertinence"),
     "The task exists on the stated basis. Nobody has undertaken it."),
    ("relate_elsewhere", ("rest_on",),
     "The task relies on, is about, or arose from something another component owns. It is not copied."),
    ("recommend_task", ("propose_for",), "A recommendation. It is not that participant's commitment."),
    ("undertake_task", ("undertake", "release", "begin", "pause", "resume", "finish"),
     "This participant's own commitment and execution. A digital mind records only its own."),
    ("record_evidence", ("record_process_run", "record_result"),
     "What was run, or what work produced and what supports it. Not that the outcome holds."),
    ("judge_sufficiency", ("record_sufficiency", "record_realisation"),
     "A result suffices in the context named, and in no other."),
    ("reconsider_task", ("reconsider", "reference_changed", "reopen", "confirm", "add_condition", "cancel_condition",
                         "apply_event"),
     "A realisation may no longer suffice in a context. The realisation stays recorded."),
    ("continue_work", ("succeed", "supersede", "define_recurrence", "spawn_instance"),
     "A genuinely different task. Reconsideration never creates one by itself."),
)

READS = frozenset(name for group, names, _ in CAPABILITIES[:2] for name in names)

PROJECTION_FIELDS = ("schema", "view", "participant", "intent", "circumstances", "narrowed_by", "total", "items")

PROJECTED_TASK_FIELDS = (
    "schema", "task_id", "ref", "statement", "basis", "reasons", "distinctions", "standing", "actionability",
    "aspects", "by_intent", "factors",
)

# What can be true of a task in one context. Several usually are.
ASPECTS = (
    "pertinent",
    "potentially pertinent",
    "deferred",
    "pertinence disputed",
    "suggested",
    "undertaken",
    "actionable",
    "in progress",
    "blocked",
    "realised",
    "requires reconsideration",
    "no longer pertinent",
)

VIEWS = (
    "all",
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
    "blocked",
    "realised",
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
        "projected_task_fields": list(PROJECTED_TASK_FIELDS),
        "aspects": list(ASPECTS),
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
            "A result that suffices for one intent does not answer a question asked for another.",
            "The same wording with new evidence is new. The same evidence and wording again is not.",
            "A caller is bound by the host that opens the engine. No request can name its own caller.",
            "A reference is written owner:kind:identifier@revision. Jethro keeps no copy of what it names.",
            "factors lists what bears on relative priority. It is not a ranking.",
            "Reconsideration is contextual. It is not invalidation, and it names its reason, origin and path.",
            "A save based on an older revision raises store.conflict. Read again and repeat the operation.",
            "apply_event with a delivery_id is applied once, however often it is delivered.",
            "Dates are not required. created_at on a task is provenance, not a deadline.",
            "Qualitative respects may use intentionality, consequentiality, dissonance, substantiation and discriminating_potential. They are not scores.",
        ],
    }


def missing_navigation_fields(card: dict) -> list[str]:
    return [field for field in NAVIGATION_FIELDS if field not in card]
