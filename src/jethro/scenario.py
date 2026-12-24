"""A human and a digital mind introducing a software product.

The digital mind identifies tasks. It does not acquire authority by doing so.
One task is realised by a Deborah process. Another depends on that task's
outcome, not on the process walk. The human is recommended a task and does
not undertake it.
"""

from __future__ import annotations

from pathlib import Path

from jethro.deborah_adapter import load_document, run_definition
from jethro.engine import Engine
from jethro.navigation import card
from jethro.store import JsonStore


class _Clock:
    def __init__(self):
        self.n = 0

    def __call__(self) -> str:
        self.n += 1
        return f"2026-12-24T00:00:00.{self.n:06d}+00:00"


def specification_path() -> Path:
    for parent in Path(__file__).resolve().parents:
        candidate = parent / "examples" / "shape-specification.cairn.md"
        if candidate.is_file():
            return candidate
    raise FileNotFoundError("examples/shape-specification.cairn.md")


def run_scenario(engine: Engine | None = None) -> dict:
    engine = engine or Engine(JsonStore(), clock=_Clock())
    if engine.clock is None:
        engine.clock = _Clock()
    engine.add_participant("participant-human", "Product owner", "human")
    engine.add_participant("participant-mind", "Digital mind", "digital_mind")
    engine.add_intent(
        "intent-introduce",
        "Develop and introduce a software product the two participants can stand behind.",
        holder="participant-human",
    )
    engine.add_outcome(
        "outcome-introduced",
        "The product has a specification the human has had a chance to review, and a name.",
        intent_id="intent-introduce",
    )
    engine.add_circumstance(
        "circumstance-reading",
        "The digital mind's reading of the shared intention to introduce the product.",
    )
    definition = load_document(specification_path().read_text(encoding="utf-8"), source_label="examples/shape-specification.cairn.md")
    tasks = {
        "draft": _task(engine, "task-draft-spec", "Draft the product specification.", "inferred"),
        "review": _task(engine, "task-review-spec", "Review the specification.", "inferred"),
        "implement": _task(engine, "task-implement", "Implement the agreed slice.", "inferred"),
        "announce": _task(engine, "task-announce", "Announce the introduction.", "inferred"),
        "scan": _task(engine, "task-market-scan", "Survey how comparable products are introduced.", "inferred"),
        "name": _task(engine, "task-name-product", "Choose the public name.", "inferred"),
    }
    for task_id in tasks.values():
        engine.relate("serves_intent", task_id, "intent-introduce", reason="The task contributes to introducing the product.")
        engine.relate("contributes_to_outcome", task_id, "outcome-introduced", reason="The introduction is observable in the specification, the review and the name.")
        engine.relate("arises_from", task_id, "circumstance-reading", reason="Identified from the shared intention, not from a calendar.")

    engine.set_pertinence("task-draft-spec", scope="*", status="pertinent", because="The specification is needed for the introduction.", basis="inferred")
    engine.undertake("task-draft-spec", "participant-mind", because="The digital mind takes the drafting.")

    engine.set_pertinence("task-review-spec", scope="*", status="pertinent", because="The draft needs a human reading.", basis="inferred")
    engine.propose_for("task-review-spec", "participant-human", because="Suitable for the human. This is a recommendation, not acceptance.")
    engine.relate("depends_on", "task-review-spec", "task-draft-spec", reason="The review depends on the drafting outcome, not on the process walk.")

    engine.set_pertinence("task-implement", scope="*", status="pertinent", because="Implementation follows an accepted review.", basis="inferred")
    engine.undertake("task-implement", "participant-mind", because="The digital mind will implement once the review is real.")
    engine.propose_for("task-implement", "participant-human", because="The slice also needs the human. They have not accepted it.")
    engine.relate("depends_on", "task-implement", "task-review-spec", reason="Implementation waits on the review outcome.")

    engine.set_pertinence("task-announce", scope="*", status="deferred", because="Announcement waits for a release decision.", basis="inferred")
    engine.add_condition(
        "task-announce", effect="become_pertinent", scope="*", when_kind="decision",
        name="release-decision", because="The announcement becomes pertinent when the release is decided.",
    )
    engine.set_pertinence("task-market-scan", scope="*", status="pertinent", because="A public introduction would need to know the field.", basis="inferred")
    engine.set_pertinence("task-name-product", scope="*", status="potential", because="A name may be needed. It is not established as pertinent yet.", basis="inferred")

    binding = engine.bind_process(
        "task-draft-spec", definition, mode="process",
        reason="The whole ShapeSpecification process realises the drafting task.",
    )
    run = run_definition(definition)
    engine.record_process_run(
        "task-draft-spec", run, because="Deborah walked the exported plan. That walk does not show the outcome holds.",
        binding_id=binding["id"],
    )
    after_run = {
        "terminal": run["terminal"],
        "establishes_outcome": run["establishes_outcome"],
        "realised": _realised(engine, "task-draft-spec"),
        "review_waiting": _ids(engine.project("waiting"), "task-review-spec"),
    }

    before = _views(engine)
    before_ids = set(engine.store.load()["tasks"])

    engine.record_realisation(
        "task-draft-spec", summary="The specification is drafted.",
        because="The participants record that the drafting outcome holds. The process walk did not do this by itself.",
    )
    after_outcome = {
        "draft_realised": _realised(engine, "task-draft-spec"),
        "review_waiting": _ids(engine.project("waiting"), "task-review-spec"),
        "review_actionable_for_human": _ids(engine.project("actionable", participant="participant-human"), "task-review-spec"),
        "review_proposed": _ids(engine.project("proposed", participant="participant-human"), "task-review-spec"),
        "implement_waiting": _ids(engine.project("waiting"), "task-implement"),
    }

    engine.apply_event(kind="decision", name="release-decision", because="The release decision was made.")
    engine.propose_for("task-announce", "participant-human", because="The announcement is now pertinent and is suggested for the human.")
    engine.add_circumstance("circumstance-private", "The introduction will stay inside one team, so a market survey is not needed.")
    engine.set_pertinence(
        "task-market-scan", scope="*", status="unnecessary",
        because="A private introduction does not need a market survey.", basis="stated",
    )
    engine.relate("arises_from", "task-market-scan", "circumstance-private", reason="The survey became unnecessary because the introduction is private.")
    engine.set_pertinence(
        "task-name-product", scope="participant-human", status="pertinent",
        because="The human now needs to choose the name.", basis="stated",
    )
    engine.propose_for("task-name-product", "participant-human", because="Suggested for the human. They have not undertaken it.")
    engine.relate(
        "depends_on", "task-announce", "task-name-product",
        reason="A newly noticed dependency: the announcement needs the name.",
    )

    after = _views(engine)
    after_ids = set(engine.store.load()["tasks"])
    navigation = {
        task_id: card(engine.store.load(), task_id)
        for task_id in ("task-review-spec", "task-draft-spec", "task-announce", "task-name-product", "task-market-scan")
    }
    return {
        "definition": {
            "plan_id": definition["plan_id"],
            "plan_revision": definition["plan_revision"],
            "process_name": definition["process_name"],
            "content_sha256": definition["content_sha256"],
            "conformance_version": definition["conformance_version"],
            "suppressed": definition["structure"]["suppressed_plan_dependencies"],
            "groups": definition["structure"]["groups"],
            "accepted_dependencies": [
                edge for edge in definition["structure"]["edges"] if edge["kind"] == "depends_on"
            ],
        },
        "after_process_run": after_run,
        "after_outcome": after_outcome,
        "before": before,
        "after": after,
        "ids_unchanged": before_ids == after_ids,
        "task_ids": sorted(after_ids),
        "draft_history_kinds": [event["kind"] for event in engine.history("task-draft-spec")],
        "navigation": navigation,
    }


def _task(engine: Engine, task_id: str, statement: str, basis: str) -> str:
    engine.add_task(statement, task_id=task_id, basis=basis, origin="Identified by the digital mind from the shared intention.")
    return task_id


def _views(engine: Engine) -> dict:
    return {
        "human_pertinent": _ids(engine.project("pertinent", participant="participant-human")),
        "mind_pertinent": _ids(engine.project("pertinent", participant="participant-mind")),
        "human_proposed": _ids(engine.project("proposed", participant="participant-human")),
        "human_undertaken": _ids(engine.project("undertaken", participant="participant-human")),
        "mind_undertaken": _ids(engine.project("undertaken", participant="participant-mind")),
        "intent": _ids(engine.project("intent", intent="intent-introduce")),
        "shared": _ids(engine.project("shared")),
        "involved": _ids(engine.project("involved")),
        "actionable": _ids(engine.project("actionable")),
        "actionable_mind": _ids(engine.project("actionable", participant="participant-mind")),
        "waiting": _ids(engine.project("waiting")),
        "deferred": _ids(engine.project("deferred")),
        "unnecessary": _ids(engine.project("unnecessary")),
        "recent": [item["task_id"] for item in engine.project("recent", limit=20)["items"]],
    }


def _ids(projection: dict, needle: str | None = None) -> list[str] | bool:
    found = [item["task_id"] for item in projection["items"]]
    if needle is None:
        return found
    return needle in found


def _realised(engine: Engine, task_id: str) -> bool:
    return bool(engine.store.load()["realisations"].get(task_id, {}).get("status") == "realised")
