"""Identity, commitment, pertinence and projection."""

from __future__ import annotations

import json

import pytest

from jethro.contracts import missing_navigation_fields
from jethro.errors import JethroError
from jethro.model import empty_workspace
from jethro.store import JsonStore


def _people(engine):
    engine.add_participant("participant-ada", "Ada", "human")
    engine.add_participant("participant-mind", "Mind", "digital_mind")
    engine.add_intent("intent-ship", "Ship something the participants can stand behind.", holder="participant-ada")
    engine.add_outcome("outcome-shipped", "The change is in use.", intent_id="intent-ship")


def test_identity_survives_wording_allocation_and_projection(engine):
    _people(engine)
    task = engine.add_task("Draft the note.", task_id="task-note", basis="stated", origin="Ada asked.")
    engine.revise_statement("task-note", "Draft the note for the release.", reason="The wording was clarified.")
    engine.set_pertinence("task-note", scope="*", status="pertinent", because="The note is needed.", basis="stated")
    engine.propose_for("task-note", "participant-ada", because="Suggested for Ada.")
    engine.undertake("task-note", "participant-mind", because="The mind accepts the drafting.")
    again = engine.get_task("task-note")
    assert again["id"] == task["id"] == "task-note"
    assert again["statement"] == "Draft the note for the release."
    kinds = [event["kind"] for event in engine.history("task-note")]
    assert kinds[0] == "task_created"
    assert "statement_revised" in kinds
    assert "commitment_undertaken" in kinds
    pertinent = {item["task_id"] for item in engine.project("pertinent")["items"]}
    intent = {item["task_id"] for item in engine.project("intent", intent="intent-ship")["items"]}
    engine.relate("serves_intent", "task-note", "intent-ship", reason="The note serves the release.")
    intent = {item["task_id"] for item in engine.project("intent", intent="intent-ship")["items"]}
    assert "task-note" in pertinent
    assert intent == {"task-note"}
    assert len(engine.project("pertinent")["items"]) == len({item["task_id"] for item in engine.project("pertinent")["items"]})


def test_views_do_not_copy_the_task(engine):
    _people(engine)
    engine.add_task("One task.", task_id="task-one", basis="inferred", origin="Noticed.")
    engine.set_pertinence("task-one", scope="*", status="pertinent", because="It matters.", basis="inferred")
    engine.relate("serves_intent", "task-one", "intent-ship", reason="It serves the intent.")
    engine.propose_for("task-one", "participant-ada", because="Suggested.")
    left = engine.project("pertinent")["items"][0]["task_id"]
    right = engine.project("intent", intent="intent-ship")["items"][0]["task_id"]
    proposed = engine.project("proposed", participant="participant-ada")["items"][0]["task_id"]
    assert left == right == proposed == "task-one"
    assert len(engine.store.load()["tasks"]) == 1


def test_recommendation_is_not_authority_to_begin(engine):
    _people(engine)
    engine.add_task("Review it.", task_id="task-review", basis="inferred", origin="The mind suggested it.")
    engine.set_pertinence("task-review", scope="*", status="pertinent", because="A review is needed.", basis="inferred")
    engine.propose_for("task-review", "participant-ada", because="Suitable for Ada. Not accepted.")
    with pytest.raises(JethroError) as raised:
        engine.begin("task-review", "participant-ada", because="Starting anyway.")
    assert raised.value.code == "authority.not_undertaken"
    item = engine.project("proposed", participant="participant-ada")["items"][0]
    assert item["distinctions"]["recommendation"] is True
    assert item["distinctions"]["established_commitment"] is False
    assert item["actionability"]["actionable"] is False
    engine.undertake("task-review", "participant-ada", because="Ada takes it.")
    begun = engine.begin("task-review", "participant-ada", because="Ada started.")
    assert begun["status"] == "in_progress"
    active = [
        rel for rel in engine.store.load()["relationships"].values()
        if rel["kind"] == "proposed_for" and rel["status"] == "active" and rel["source"] == "task-review"
    ]
    assert active == []
    assert any(event["kind"] == "commitment_undertaken" for event in engine.history("task-review"))


def test_shared_task_keeps_both_recommendation_and_commitment(engine):
    _people(engine)
    engine.add_task("Implement the slice.", task_id="task-slice", basis="inferred", origin="Noticed.")
    engine.set_pertinence("task-slice", scope="*", status="pertinent", because="The slice is in scope.", basis="inferred")
    engine.undertake("task-slice", "participant-mind", because="The mind will implement.")
    engine.propose_for("task-slice", "participant-ada", because="Ada's part is only a suggestion.")
    unscoped = engine.project("pertinent")["items"][0]["distinctions"]
    assert unscoped["recommendation"] is True
    assert unscoped["established_commitment"] is True
    assert engine.project("shared")["items"] == []
    assert [item["task_id"] for item in engine.project("involved")["items"]] == ["task-slice"]
    human = engine.project("proposed", participant="participant-ada")["items"][0]["distinctions"]
    assert human["recommendation"] is True
    assert human["established_commitment"] is False
    mind = engine.project("undertaken", participant="participant-mind")["items"][0]["distinctions"]
    assert mind["established_commitment"] is True
    assert mind["recommendation"] is False


def test_process_run_is_not_an_outcome_and_unnecessary_does_not_unblock(engine):
    _people(engine)
    engine.add_task("Draft.", task_id="task-draft", basis="stated", origin="Stated.")
    engine.add_task("Review.", task_id="task-review", basis="stated", origin="Stated.")
    engine.set_pertinence("task-draft", scope="*", status="pertinent", because="Needed.", basis="stated")
    engine.set_pertinence("task-review", scope="*", status="pertinent", because="Needed.", basis="stated")
    engine.undertake("task-review", "participant-ada", because="Ada will review once the draft holds.")
    engine.relate("depends_on", "task-review", "task-draft", reason="The review waits on the draft outcome.")
    engine.record_process_run(
        "task-draft",
        {"terminal": "complete", "steps": [{"id": "s1", "status": "completed"}], "errors": []},
        because="A walk finished. That is not the outcome.",
    )
    assert engine.store.load()["realisations"].get("task-draft") is None
    assert engine.project("waiting")["items"][0]["task_id"] == "task-review"
    evidence = engine.navigate("task-draft")["evidence"][0]
    assert evidence["establishes_outcome"] is False
    engine.set_pertinence("task-draft", scope="*", status="unnecessary", because="The draft is no longer needed.", basis="stated")
    assert engine.get_task("task-draft")["id"] == "task-draft"
    waiting = {item["task_id"] for item in engine.project("waiting")["items"]}
    assert waiting == {"task-review"}
    engine.record_realisation("task-draft", summary="The draft holds.", because="The outcome was recorded explicitly.")
    assert engine.store.load()["realisations"]["task-draft"]["status"] == "realised"
    assert engine.project("waiting")["items"] == []
    actionable = engine.project("actionable", participant="participant-ada")["items"]
    assert [item["task_id"] for item in actionable] == ["task-review"]


def test_events_move_pertinence_without_a_calendar(engine):
    _people(engine)
    engine.add_task("Announce.", task_id="task-announce", basis="inferred", origin="Noticed.")
    engine.add_task("Name it.", task_id="task-name", basis="inferred", origin="Noticed.")
    engine.set_pertinence("task-announce", scope="*", status="deferred", because="Wait for a decision.", basis="inferred")
    engine.add_condition(
        "task-announce", effect="become_pertinent", scope="*", when_kind="decision",
        name="release-decision", because="The announcement waits on the release decision.",
    )
    assert [item["task_id"] for item in engine.project("deferred")["items"]] == ["task-announce"]
    assert engine.project("pertinent")["items"] == []
    matched = engine.apply_event(kind="decision", name="release-decision", because="The release was decided.")
    assert [row["task_id"] for row in matched] == ["task-announce"]
    assert engine.project("deferred")["items"] == []
    assert [item["task_id"] for item in engine.project("pertinent")["items"]] == ["task-announce"]
    engine.set_pertinence("task-name", scope="*", status="potential", because="Maybe.", basis="inferred")
    engine.set_pertinence("task-name", scope="participant-ada", status="pertinent", because="Ada needs the name.", basis="stated")
    human = {item["task_id"] for item in engine.project("pertinent", participant="participant-ada")["items"]}
    mind = {item["task_id"] for item in engine.project("pertinent", participant="participant-mind")["items"]}
    assert "task-name" in human
    assert "task-name" not in mind
    engine.add_condition(
        "task-name", effect="reopen", scope="*", when_kind="information",
        name="name-rejected", because="A rejected name makes the task pertinent again.",
    )
    engine.set_pertinence("task-name", scope="*", status="unnecessary", because="A name was chosen.", basis="stated")
    engine.apply_event(kind="information", name="name-rejected", because="The chosen name was rejected.")
    assert engine.navigate("task-name")["pertinence"]
    statuses = {row["scope"]: row["status"] for row in engine.navigate("task-name")["pertinence"]}
    assert statuses["*"] == "pertinent"
    assert statuses["participant-ada"] == "pertinent"


def test_enables_blocks_only_when_asked_and_part_of_does_not(engine):
    _people(engine)
    engine.add_task("Parent.", task_id="task-parent", basis="stated", origin="Stated.")
    engine.add_task("Child.", task_id="task-child", basis="stated", origin="Stated.")
    engine.add_task("Follows.", task_id="task-follows", basis="stated", origin="Stated.")
    for task_id in ("task-parent", "task-child", "task-follows"):
        engine.set_pertinence(task_id, scope="*", status="pertinent", because="In scope.", basis="stated")
        engine.undertake(task_id, "participant-ada", because="Ada has it.")
    engine.relate("part_of", "task-child", "task-parent", reason="Optional composition.")
    engine.relate("enables", "task-follows", "task-parent", reason="The parent helps, and does not block.", blocking=False)
    assert {item["task_id"] for item in engine.project("actionable")["items"]} == {
        "task-parent", "task-child", "task-follows",
    }
    engine.relate("enables", "task-follows", "task-child", reason="This enablement is a prerequisite of the child.", blocking=True)
    follows = engine.navigate("task-follows")["actionability"]
    child = engine.navigate("task-child")
    assert follows["actionable"] is True
    assert child["actionability"]["actionable"] is False
    assert child["actionability"]["waiting"] is True
    assert child["dependencies"][0]["task_id"] == "task-follows"
    with pytest.raises(JethroError) as raised:
        engine.relate("depends_on", "task-child", "task-parent", reason="No.", blocking=False)
    assert raised.value.code == "relation.blocking"


def test_navigation_card_exposes_the_public_fields(engine):
    _people(engine)
    engine.add_circumstance("circumstance-reading", "A reading of the intent.")
    engine.add_task("Write it.", task_id="task-write", basis="stated", origin="From the reading.")
    engine.relate("serves_intent", "task-write", "intent-ship", reason="It serves the intent.")
    engine.relate("contributes_to_outcome", "task-write", "outcome-shipped", reason="It contributes.")
    engine.relate("arises_from", "task-write", "circumstance-reading", reason="It arose from the reading.")
    engine.set_pertinence("task-write", scope="*", status="pertinent", because="Needed.", basis="stated")
    card = engine.navigate("task-write", participant="participant-ada")
    assert missing_navigation_fields(card) == []
    assert card["schema"] == "jethro.navigation.v2"
    assert card["purpose"][0]["intent_id"] == "intent-ship"
    assert card["arose_from"][0]["circumstance_id"] == "circumstance-reading"
    assert card["actionability"]["actionable"] is False
    assert "participant-ada has not undertaken" in card["actionability"]["because"][0]


def test_store_round_trip_and_rejection(tmp_path):
    from jethro.engine import Engine

    path = tmp_path / "workspace.json"
    store = JsonStore(path)
    engine = Engine(store, clock=lambda: "2026-12-24T00:00:00+00:00")
    engine.add_task("Persist me.", task_id="task-kept", basis="stated", origin="Recorded.")
    text = path.read_text(encoding="utf-8")
    assert text.endswith("\n")
    assert json.loads(text.splitlines()[0])["schema"] == "jethro.journal.v1"
    assert JsonStore(path).load()["schema"] == empty_workspace()["schema"]
    reloaded = Engine(JsonStore(path), clock=lambda: "2026-12-24T00:00:01+00:00")
    assert reloaded.get_task("task-kept")["statement"] == "Persist me."
    returned = store.load()
    returned["tasks"]["task-kept"]["statement"] = "mutated"
    assert store.load()["tasks"]["task-kept"]["statement"] == "Persist me."
    path.write_text('{"schema": "other"}\n', encoding="utf-8")
    with pytest.raises(ValueError):
        JsonStore(path).load()


def test_torn_journal_tail_is_not_a_commit(tmp_path):
    from jethro.engine import Engine

    path = tmp_path / "workspace.json"
    engine = Engine(JsonStore(path), clock=lambda: "2026-12-24T00:00:00+00:00")
    engine.add_task("Keep me.", task_id="task-kept", basis="stated", origin="Recorded.")
    committed = path.stat().st_size
    with path.open("a", encoding="utf-8") as handle:
        handle.write('{"revision":99,"upserts":{"tasks":{"task-lost":{')
    reloaded = JsonStore(path)
    assert "task-kept" in reloaded.load()["tasks"]
    assert "task-lost" not in reloaded.load()["tasks"]
    Engine(reloaded, clock=lambda: "2026-12-24T00:00:01+00:00").add_task(
        "After the tear.", task_id="task-next", basis="stated", origin="Recovered.",
    )
    restored = JsonStore(path).load()
    assert "task-kept" in restored["tasks"]
    assert "task-next" in restored["tasks"]
    assert "task-lost" not in restored["tasks"]
    assert path.stat().st_size > committed
    assert path.read_bytes().endswith(b"\n")


def test_changes_need_a_reason_and_a_real_endpoint(engine):
    with pytest.raises(JethroError) as raised:
        engine.add_task("  ", task_id="task-blank")
    assert raised.value.code == "task.statement"
    engine.add_task("Real.", task_id="task-real", basis="stated", origin="Stated.")
    with pytest.raises(JethroError) as raised:
        engine.relate("depends_on", "task-real", "task-real", reason="A loop.")
    assert raised.value.code == "relation.loop"
    with pytest.raises(JethroError) as raised:
        engine.set_pertinence("task-real", scope="*", status="pertinent", because="  ", basis="stated")
    assert raised.value.code == "reason.missing"
    with pytest.raises(JethroError) as raised:
        engine.release("task-real", "participant-missing", because="Nobody had it.")
    assert raised.value.code == "commitment.missing"
