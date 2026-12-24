"""Relational behaviour beyond the 0.1 defects: context, succession, collaboration, cycles."""

from __future__ import annotations

import pytest

from jethro.errors import JethroError


def _people(engine):
    engine.add_participant("participant-ada", "Ada", "human")
    engine.add_participant("participant-mind", "Mind", "digital_mind")
    engine.add_intent("intent-introduce", "Introduce the work.", holder="participant-ada")
    engine.add_intent("intent-archive", "Keep a private record.", holder="participant-ada")
    engine.add_circumstance("circumstance-release", "A release is being prepared.")
    engine.add_outcome("outcome-introduced", "The work is introduced.", intent_id="intent-introduce")


def _ready(engine, task_id, statement, participant="participant-ada"):
    engine.add_task(statement, task_id=task_id, basis="stated", origin="Stated.")
    engine.set_pertinence(task_id, scope="*", status="pertinent", because="Needed.", basis="stated")
    engine.undertake(task_id, participant, because=f"{participant} accepts it.")
    return task_id


def test_combined_contexts_keep_contradictory_pertinence(engine):
    _people(engine)
    _ready(engine, "task-name", "Name the product.")
    engine.relate("serves_intent", "task-name", "intent-introduce", reason="Naming serves the introduction.")
    engine.relate("serves_intent", "task-name", "intent-archive", reason="The name is also mentioned in the archive.")
    engine.set_pertinence(
        "task-name",
        participant="participant-ada",
        intent="intent-introduce",
        circumstances=["circumstance-release"],
        status="pertinent",
        because="Ada needs the name for this release.",
        basis="stated",
        respects={"intentionality": "It serves the introduction Ada holds."},
        degree="worth proposing",
    )
    engine.set_pertinence(
        "task-name",
        participant="participant-ada",
        intent="intent-archive",
        status="unnecessary",
        because="The archive does not need a new name.",
        basis="stated",
    )
    engine.set_pertinence(
        "task-name",
        participant="participant-mind",
        intent="intent-introduce",
        status="potential",
        because="The mind might help, and has not been asked.",
        basis="inferred",
    )
    introduce = engine.project(
        "pertinent", participant="participant-ada", intent="intent-introduce",
        circumstances=["circumstance-release"],
    )
    archive = engine.project("pertinent", participant="participant-ada", intent="intent-archive")
    mind = engine.project("pertinent", participant="participant-mind", intent="intent-introduce")
    unscoped = engine.project("pertinent")
    assert [item["task_id"] for item in introduce["items"]] == ["task-name"]
    assert introduce["items"][0]["standing"]["degree"] == "worth proposing"
    assert introduce["items"][0]["standing"]["respects"]["intentionality"].startswith("It serves")
    assert archive["items"] == []
    assert mind["items"] == []
    # The shared assessment is a different context and is not overwritten.
    assert [item["task_id"] for item in unscoped["items"]] == ["task-name"]
    with pytest.raises(JethroError) as raised:
        engine.set_pertinence(
            "task-name", scope="*", status="pertinent", because="No.", basis="stated", degree=4,
        )
    assert raised.value.code == "pertinence.degree"


def test_reopen_successor_recurrence_and_dependent_reconsideration(engine):
    _people(engine)
    _ready(engine, "task-review", "Review this release.")
    _ready(engine, "task-implement", "Implement this release.", participant="participant-mind")
    _ready(engine, "task-notes", "File the meeting notes.")
    engine.relate("depends_on", "task-implement", "task-review", reason="Implementation waits on the review outcome.")
    engine.record_realisation("task-review", summary="The review held.", because="The review was completed.")
    engine.record_realisation("task-implement", summary="The release was implemented.", because="Implementation followed the review.")
    engine.record_realisation("task-notes", summary="The notes were filed.", because="The notes do not depend on the review.")
    review_evidence = list(engine.store.load()["realisations"]["task-review"]["evidence_ids"])

    engine.reopen("task-review", because="Contrary evidence arrived after the review.")
    review = engine.navigate("task-review")
    assert review["actionability"]["actionable"] is True
    assert review["succession"]["reopened"] is True
    assert review["historical_outcomes"][0]["status"] == "realised"
    assert review_evidence[0] in engine.store.load()["realisations"]["task-review"]["evidence_ids"]
    assert engine.store.load()["realisations"]["task-implement"]["status"] == "under_reconsideration"
    assert engine.store.load()["realisations"]["task-notes"]["status"] == "realised"
    assert any(event["kind"] == "outcome_realised" for event in engine.history("task-review"))

    successor = engine.succeed(
        "task-review", "Review the subsequent release.", because="The next release needs its own review.",
        successor_id="task-review-next",
    )
    assert successor["id"] == "task-review-next"
    assert successor["id"] != "task-review"
    assert engine.navigate("task-review")["succession"]["successors"] == ["task-review-next"]
    assert engine.navigate("task-review-next")["succession"]["predecessors"] == ["task-review"]
    assert engine.store.load()["realisations"].get("task-review-next") is None

    engine.define_recurrence("recur-status", "Write the status note.", because="The note is needed each release.")
    first = engine.spawn_instance("recur-status", because="The first release.", task_id="task-status-1")
    second = engine.spawn_instance("recur-status", because="The next release.", task_id="task-status-2")
    assert first["id"] != second["id"]
    assert engine.navigate("task-status-1")["succession"]["recurrence"] == ["recur-status"]
    assert engine.navigate("task-status-2")["succession"]["recurrence"] == ["recur-status"]
    assert engine.get_task("task-review")["id"] == "task-review"


def test_contributions_are_not_duplicate_tasks_and_redundancy_is_visible(engine):
    _people(engine)
    _ready(engine, "task-draft", "Draft the specification.")
    engine.undertake("task-draft", "participant-mind", because="The mind will work on the same draft.")
    engine.contribute(
        "task-draft", "participant-mind", "collaborative",
        because="The mind drafts with Ada.", purpose="shared drafting",
    )
    engine.begin("task-draft", "participant-ada", because="Ada started.")
    engine.begin(
        "task-draft", "participant-mind", because="The mind joined the same draft.",
        contribution="collaborative",
    )
    card = engine.navigate("task-draft")
    assert {row["participant_id"] for row in card["executions"]} == {"participant-ada", "participant-mind"}
    assert all(row["redundancy"] is None for row in card["executions"])
    assert card["contributions"][0]["mode"] == "collaborative"
    assert len(engine.store.load()["tasks"]) == 1

    _ready(engine, "task-check", "Check the specification.")
    engine.undertake("task-check", "participant-mind", because="The mind will also check.")
    engine.begin("task-check", "participant-ada", because="Ada started a check.")
    engine.begin("task-check", "participant-mind", because="The mind started the same check.")
    redundant = engine.navigate("task-check")["executions"]
    assert {row["redundancy"] for row in redundant} == {"unintentional"}

    _ready(engine, "task-verify", "Verify the specification.")
    engine.undertake("task-verify", "participant-mind", because="The mind will verify independently.")
    engine.begin("task-verify", "participant-ada", because="Ada verifies.")
    engine.begin(
        "task-verify", "participant-mind", because="An independent check was asked for.",
        contribution="verification", purpose="intentional_repetition",
    )
    verified = {row["participant_id"]: row["redundancy"] for row in engine.navigate("task-verify")["executions"]}
    assert verified["participant-mind"] is None

    part = engine.delegate(
        "task-draft", "participant-ada", "Check the wording.",
        because="Ada takes the wording as a part of the draft.", task_id_for_part="task-wording",
    )
    assert part["id"] == "task-wording"
    assert engine.get_task("task-draft")["id"] == "task-draft"
    assert engine.project("shared")["items"]
    shared = {item["task_id"] for item in engine.project("shared")["items"]}
    assert "task-draft" in shared
    assert "task-check" in shared


def test_attention_is_narrower_than_everything_related_to_a_participant(engine):
    _people(engine)
    _ready(engine, "task-ready", "Start this.")
    _ready(engine, "task-blocked", "Wait for the draft.")
    _ready(engine, "task-live", "Continue this.")
    engine.add_task("Maybe later.", task_id="task-maybe", basis="inferred", origin="Noticed.")
    engine.set_pertinence("task-maybe", scope="participant-ada", status="potential", because="Maybe.", basis="inferred")
    engine.propose_for("task-maybe", "participant-ada", because="Only a possibility.")
    engine.add_task("Please take this.", task_id="task-ask", basis="recommended", origin="Suggested.")
    engine.set_pertinence("task-ask", scope="*", status="pertinent", because="It needs a decision.", basis="recommended")
    engine.propose_for("task-ask", "participant-ada", because="Suggested for Ada.")
    engine.relate("depends_on", "task-blocked", "task-ready", reason="The blocked task waits on the ready one.")
    engine.begin("task-live", "participant-ada", because="Ada is doing it.")
    engine.pause("task-live", "participant-ada", because="Ada paused.")
    attention = {item["task_id"] for item in engine.project("attention", participant="participant-ada")["items"]}
    assert "task-ready" in attention
    assert "task-ask" in attention
    assert "task-blocked" not in attention
    assert "task-maybe" not in attention
    assert "task-live" not in attention
    ready = engine.navigate("task-ready", participant="participant-ada")["standing"]["labels"]
    assert "pertinent" in ready
    assert "ready to begin" in ready
    assert "realised" not in ready


def test_blocking_cycles_are_kept_and_distinguished_from_harmless_loops(engine):
    _people(engine)
    for task_id in ("task-a", "task-b", "task-c", "task-d", "task-e"):
        _ready(engine, task_id, task_id)
    engine.relate("depends_on", "task-a", "task-b", reason="A waits on B.")
    engine.relate("depends_on", "task-b", "task-a", reason="B waits on A.")
    cycle = engine.navigate("task-a")["dependency_dissonance"]
    assert cycle
    assert "task-a" in cycle[0]["path"] and "task-b" in cycle[0]["path"]
    assert engine.navigate("task-a")["actionability"]["actionable"] is False
    assert engine.navigate("task-a")["actionability"]["waiting"] is False
    active = [
        rel for rel in engine.store.load()["relationships"].values()
        if rel["status"] == "active" and rel["kind"] == "depends_on"
    ]
    assert len(active) >= 2

    engine.relate("depends_on", "task-c", "task-d", reason="C waits on D.")
    engine.relate("depends_on", "task-d", "task-e", reason="D waits on E.")
    engine.relate("depends_on", "task-e", "task-c", reason="E waits on C.")
    longer = engine.navigate("task-c")["dependency_dissonance"]
    assert any(path.count("task-d") and path.count("task-e") for path in (row["path"] for row in longer))

    engine.relate(
        "depends_on", "task-a", "task-c", reason="Not active yet.",
        detail={"active": False},
    )
    # An inactive edge does not by itself add a new deadlock. The A-B cycle remains.
    paths = [tuple(row["path"]) for row in engine.navigate("task-a")["dependency_dissonance"]]
    assert any("task-b" in path for path in paths)

    engine.add_task("Loop.", task_id="task-loop", basis="stated", origin="Stated.")
    engine.add_task("Body.", task_id="task-body", basis="stated", origin="Stated.")
    engine.set_pertinence("task-loop", scope="*", status="pertinent", because="Needed.", basis="stated")
    engine.set_pertinence("task-body", scope="*", status="pertinent", because="Needed.", basis="stated")
    engine.undertake("task-loop", "participant-ada", because="Ada has the loop.")
    engine.undertake("task-body", "participant-ada", because="Ada has the body.")
    engine.relate("iterates_with", "task-body", "task-loop", reason="The body repeats with the loop.")
    engine.relate("enables", "task-loop", "task-body", reason="The loop helps the body and does not block.", blocking=False)
    assert engine.navigate("task-body")["actionability"]["actionable"] is True
    assert engine.navigate("task-loop")["dependency_dissonance"] == [] or all(
        "task-loop" not in row["path"] or "task-body" not in row["path"]
        for row in engine.navigate("task-loop")["dependency_dissonance"]
        if row.get("status", "unresolved") == "unresolved" and "task-a" not in row["path"]
    )

    definition_a = {
        "content_sha256": "aa" * 32,
        "plan_id": "plan_a",
        "plan_revision": 1,
        "process_name": "ProcessA",
        "steps": [{"id": "s1", "name": "one", "action": "One."}],
    }
    definition_b = {
        "content_sha256": "bb" * 32,
        "plan_id": "plan_b",
        "plan_revision": 2,
        "process_name": "ProcessB",
        "steps": [{"id": "s1", "name": "two", "action": "Two."}],
    }
    engine.bind_process("task-d", definition_a, mode="process", reason="Process A realises D.")
    engine.bind_process("task-e", definition_b, mode="process", reason="Process B realises E.")
    cross = engine.navigate("task-d")
    assert cross["realising_process"]["process_name"] == "ProcessA"
    assert any("task-e" in row["path"] and "task-c" in row["path"] for row in cross["dependency_dissonance"])


def test_duplicate_delivery_does_not_repeat_an_effect_and_a_retired_condition_stays_retired(engine):
    _people(engine)
    engine.add_task("Announce.", task_id="task-announce", basis="stated", origin="Stated.")
    engine.set_pertinence("task-announce", scope="*", status="deferred", because="Wait.", basis="stated")
    engine.add_condition(
        "task-announce", effect="become_pertinent", scope="*", when_kind="decision",
        name="release", because="Wait for the decision.", recurring=True,
    )
    first = engine.apply_event(kind="decision", name="release", because="Decided.", delivery_id="delivery-release")
    again = engine.apply_event(kind="decision", name="release", because="The same notice.", delivery_id="delivery-release")
    assert [row["id"] for row in first] == [row["id"] for row in again]
    pertinent = [
        row for row in engine.store.load()["pertinences"].values()
        if row["task_id"] == "task-announce" and row["active"] and row["status"] == "pertinent"
    ]
    assert len(pertinent) == 1
    engine.set_pertinence("task-announce", scope="*", status="unnecessary", because="Withdrawn.", basis="stated")
    engine.apply_event(kind="decision", name="release", because="A later decision.", delivery_id="delivery-release-2")
    statuses = {
        row["scope"]: row["status"]
        for row in engine.navigate("task-announce")["pertinence"]
    }
    assert statuses["*"] == "pertinent"
    condition = engine.navigate("task-announce")["conditions"][0]
    engine.cancel_condition(condition["id"], because="The condition is no longer relevant.")
    engine.set_pertinence("task-announce", scope="*", status="deferred", because="Held.", basis="stated")
    matched = engine.apply_event(kind="decision", name="release", because="After cancellation.", delivery_id="delivery-release-3")
    assert matched == []
    assert engine.navigate("task-announce")["pertinence"][0]["status"] == "deferred"
