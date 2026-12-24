"""Review findings from Jethro 0.1.0, stated as the behaviour 0.2 requires.

These tests were written against the unfixed engine. Each one names a defect
Graham's review recorded at commit b431cce.
"""

from __future__ import annotations

import pytest

from jethro.errors import JethroError
from jethro.model import empty_workspace
from jethro.store import JsonStore


def _people(engine):
    engine.add_participant("participant-ada", "Ada", "human")
    engine.add_participant("participant-mind", "Mind", "digital_mind")
    engine.add_intent("intent-introduce", "Introduce the work.", holder="participant-ada")
    engine.add_intent("intent-archive", "Keep a private record.", holder="participant-ada")
    engine.add_outcome("outcome-introduced", "The work is introduced.", intent_id="intent-introduce")


def _task(engine, task_id, statement="Do the work."):
    engine.add_task(statement, task_id=task_id, basis="stated", origin="Stated.")
    return task_id


def _definition(step_id="s1", name="only"):
    return {
        "content_sha256": "ab" * 32,
        "plan_id": "plan_sample",
        "plan_revision": 1,
        "process_name": "Sample",
        "steps": [{"id": step_id, "name": name, "action": "Do the step."}],
    }


def test_pertinence_to_one_intent_does_not_appear_in_another(engine):
    """Finding: a pertinent assessment for one intent leaked into other intent views."""
    _people(engine)
    _task(engine, "task-review", "Review the specification.")
    engine.relate("serves_intent", "task-review", "intent-introduce", reason="The review serves the introduction.")
    engine.relate("serves_intent", "task-review", "intent-archive", reason="The same review was also linked to the archive.")
    engine.set_pertinence(
        "task-review", scope="intent-introduce", status="pertinent",
        because="The introduction needs this review.", basis="stated",
    )
    engine.set_pertinence(
        "task-review", scope="intent-archive", status="unnecessary",
        because="The archive does not need this review.", basis="stated",
    )
    introduce = {item["task_id"] for item in engine.project("intent", intent="intent-introduce")["items"]}
    archive = {item["task_id"] for item in engine.project("intent", intent="intent-archive")["items"]}
    unscoped = {item["task_id"] for item in engine.project("pertinent")["items"]}
    assert "task-review" in introduce
    assert "task-review" not in archive
    assert "task-review" not in unscoped


def test_participant_pertinence_does_not_leak_into_another_participant_or_intent(engine):
    _people(engine)
    _task(engine, "task-name", "Name the product.")
    engine.relate("serves_intent", "task-name", "intent-introduce", reason="Naming serves the introduction.")
    engine.set_pertinence("task-name", scope="*", status="potential", because="It might matter.", basis="inferred")
    engine.set_pertinence(
        "task-name", scope="participant-ada", status="pertinent",
        because="Ada is the person who would propose the name.", basis="stated",
    )
    ada = {item["task_id"] for item in engine.project("pertinent", participant="participant-ada")["items"]}
    mind = {item["task_id"] for item in engine.project("pertinent", participant="participant-mind")["items"]}
    intent = {item["task_id"] for item in engine.project("intent", intent="intent-introduce")["items"]}
    assert "task-name" in ada
    assert "task-name" not in mind
    assert "task-name" not in intent


def test_reopening_a_realised_task_makes_it_actionable_again(engine):
    """Finding: reopen changed pertinence and left the task irreversibly realised."""
    _people(engine)
    _task(engine, "task-review", "Review the specification.")
    engine.set_pertinence("task-review", scope="*", status="pertinent", because="A review is needed.", basis="stated")
    engine.undertake("task-review", "participant-ada", because="Ada accepts the review.")
    engine.record_realisation("task-review", summary="The review held.", because="The review was completed.")
    before = engine.store.load()["realisations"]["task-review"]
    assert before["status"] == "realised"
    evidence = list(before["evidence_ids"])
    engine.add_condition(
        "task-review", effect="reopen", scope="*", when_kind="information",
        name="contrary-evidence", because="New evidence can require the review to be reconsidered.",
    )
    engine.apply_event(kind="information", name="contrary-evidence", because="Contrary evidence arrived.")
    report = engine.navigate("task-review")["actionability"]
    assert report["actionable"] is True
    current = engine.store.load()["realisations"]["task-review"]
    assert evidence[0] in current["evidence_ids"]
    assert current["status"] != "realised"


def test_two_participants_beginning_one_task_keep_separate_executions(engine):
    """Finding: the second begin replaced the first participant's execution record."""
    _people(engine)
    _task(engine, "task-draft", "Draft the specification.")
    engine.set_pertinence("task-draft", scope="*", status="pertinent", because="The draft is needed.", basis="stated")
    engine.undertake("task-draft", "participant-ada", because="Ada will draft.")
    engine.undertake("task-draft", "participant-mind", because="The mind will draft with Ada.")
    engine.begin("task-draft", "participant-ada", because="Ada started.")
    engine.begin("task-draft", "participant-mind", because="The mind started.")
    executions = list(engine.store.load()["executions"].values())
    found = {row["participant_id"] for row in executions if row["task_id"] == "task-draft"}
    assert found == {"participant-ada", "participant-mind"}


def test_blocking_enablement_blocks_the_enabled_task(engine):
    """Finding: an explicit blocking enablement blocked the enabling task."""
    _people(engine)
    _task(engine, "task-draft", "Draft.")
    _task(engine, "task-review", "Review.")
    for task_id in ("task-draft", "task-review"):
        engine.set_pertinence(task_id, scope="*", status="pertinent", because="Needed.", basis="stated")
        engine.undertake(task_id, "participant-ada", because="Ada has it.")
    engine.relate(
        "enables", "task-draft", "task-review",
        reason="The draft is a prerequisite of the review.", blocking=True,
    )
    draft = engine.navigate("task-draft")
    review = engine.navigate("task-review")
    assert draft["actionability"]["actionable"] is True
    assert review["actionability"]["actionable"] is False
    assert review["actionability"]["waiting"] is True
    assert review["dependencies"][0]["task_id"] == "task-draft"


def test_failed_rebind_keeps_the_previous_binding(engine):
    """Finding: rebind retired the current process before the replacement was valid."""
    _people(engine)
    _task(engine, "task-draft", "Draft.")
    binding = engine.bind_process(
        "task-draft", _definition(), mode="process", reason="The whole process realises the draft.",
    )
    with pytest.raises(JethroError) as raised:
        engine.rebind_process(
            "task-draft", _definition(), reason="Point it at a missing step.",
            mode="step", steps=["missing-step"],
        )
    assert raised.value.code == "process.step_missing"
    active = [
        rel for rel in engine.store.load()["relationships"].values()
        if rel["kind"] == "realised_by" and rel["status"] == "active" and rel["source"] == "task-draft"
    ]
    assert [rel["id"] for rel in active] == [binding["id"]]


def test_a_retired_event_trigger_does_not_change_pertinence(engine):
    """Finding: retiring the trigger relationship left the condition able to fire."""
    _people(engine)
    _task(engine, "task-announce", "Announce.")
    engine.set_pertinence(
        "task-announce", scope="*", status="deferred", because="Wait.", basis="stated",
    )
    condition = engine.add_condition(
        "task-announce", effect="become_pertinent", scope="*", when_kind="decision",
        name="release-decision", because="The announcement waits on the release decision.",
    )
    relationship = next(
        rel for rel in engine.store.load()["relationships"].values()
        if rel["target"] == condition["id"]
    )
    engine.retire_relationship(relationship["id"], reason="The trigger was withdrawn.")
    matched = engine.apply_event(kind="decision", name="release-decision", because="The release was decided.")
    assert matched == []
    statuses = {
        row["scope"]: row["status"]
        for row in engine.navigate("task-announce")["pertinence"]
        if row.get("active", True)
    }
    assert statuses["*"] == "deferred"


def test_concurrent_saves_do_not_drop_the_other_writer(tmp_path):
    """Finding: two saves of one workspace could replace each other without notice."""
    path = tmp_path / "workspace.json"
    first = JsonStore(path)
    first.save(empty_workspace())
    left = JsonStore(path).load()
    right = JsonStore(path).load()
    left["tasks"]["task-left"] = {
        "id": "task-left",
        "statement": "Left.",
        "basis": "stated",
        "origin": {"note": "", "source": ""},
        "created_at": "t",
        "updated_at": "t",
    }
    right["tasks"]["task-right"] = {
        "id": "task-right",
        "statement": "Right.",
        "basis": "stated",
        "origin": {"note": "", "source": ""},
        "created_at": "t",
        "updated_at": "t",
    }
    JsonStore(path).save(left)
    with pytest.raises(JethroError) as raised:
        JsonStore(path).save(right)
    assert raised.value.code == "store.conflict"
    kept = JsonStore(path).load()["tasks"]
    assert "task-left" in kept
    assert "task-right" not in kept


