"""Machine-readable shapes a navigator or Abigail can consume.

These dictionaries describe the public JSON. They are not a second task model.
"""

from __future__ import annotations

from jethro.refs import REFERENCE_CONTRACT

SCHEMA_VERSION = "jethro.public.v4"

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
    ("discover_tasks", ("project", "compare", "task_candidates"), None),
    ("navigate_tasks", ("get_task", "navigate", "explain", "traverse", "dependencies", "history", "realisation",
                        "look_up", "task_at", "feed", "unapplied", "changes"), None),
    ("establish_people_and_purposes", ("add_participant", "add_intent", "add_outcome", "add_circumstance"), None),
    ("establish_task", ("add_task", "revise_statement", "relate", "retire_relationship", "set_pertinence"),
     "The task exists on the stated basis. Nobody has undertaken it."),
    ("say_which_task", ("establish_task", "settle_identity"),
     "Whether work is a task that exists, or one of its own. The caller judges. Doubt is kept as doubt."),
    ("relate_elsewhere", ("rest_on", "state_instance", "state_history"),
     "The task relies on, is about, or arose from something another component owns. It is not copied."),
    ("follow_changes", ("take_up", "reconcile"),
     "What another component changed was taken up here, as far as the position named, and once."),
    ("recommend_task", ("propose_for",), "A recommendation. It is not that participant's commitment."),
    ("undertake_task", ("undertake", "release", "begin", "pause", "resume", "finish"),
     "This participant's own commitment and execution. A digital mind records only its own."),
    ("record_evidence", ("record_process_run", "record_result"),
     "What was run, or what work produced and what supports it. Not that the outcome holds."),
    ("judge_sufficiency", ("record_sufficiency", "record_realisation"),
     "A result suffices for what is named. For any other intent it is uncertain whether it does."),
    ("reconsider_task", ("reconsider", "reference_changed", "reopen", "confirm", "add_condition", "cancel_condition",
                         "apply_event"),
     "A realisation may no longer suffice in a context. The realisation stays recorded."),
    ("continue_work", ("succeed", "supersede", "define_recurrence", "spawn_instance"),
     "A genuinely different task. Reconsideration never creates one by itself."),
)

READS = frozenset(name for group, names, _ in CAPABILITIES[:2] for name in names)

PROJECTION_FIELDS = ("schema", "view", "participant", "intent", "circumstances", "narrowed_by", "total", "items")

PROJECTED_TASK_FIELDS = (
    "schema", "task_id", "ref", "revision", "statement", "basis", "reasons", "distinctions", "standing", "actionability",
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
    "sufficiency uncertain",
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
    "uncertain",
    "deferred",
    "reconsideration",
    "unnecessary",
    "superseded",
    "recent",
)


def public_contract() -> dict:
    return {
        "schema": SCHEMA_VERSION,
        "references": REFERENCE_CONTRACT,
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
            "A result judged sufficient without naming an intent is uncertain for each particular one.",
            "New evidence asks again. Evidence already given does not, in any words, unless the caller says that its meaning changed.",
            "An answer settles the grounds it was given for. Other grounds stay open, here and in what relies on this.",
            "The order of a reference's revisions is what its owner stated. Arrival order and identifiers say nothing.",
            "Equal wording does not make two tasks one, and rewording does not make one task two.",
            "A caller is bound by the host that opens the engine. No request can name its own caller.",
            "A reference is written authority:instance/kind/identifier@revision (keturah.reference.v1). It gives no permission, and Jethro keeps no copy of what it names.",
            "factors lists what bears on relative priority. It is not a ranking.",
            "Reconsideration is contextual. It is not invalidation, and it names its reason, origin and path.",
            "A save based on an older revision raises store.conflict. Read again and repeat the operation.",
            "A change with a delivery_id is applied once, however often it is delivered. The id is refused for other content.",
            "Dates are not required. created_at on a task is provenance, not a deadline.",
            "Qualitative respects may use intentionality, consequentiality, dissonance, substantiation and discriminating_potential. They are not scores.",
        ],
    }


def missing_navigation_fields(card: dict) -> list[str]:
    return [field for field in NAVIGATION_FIELDS if field not in card]
