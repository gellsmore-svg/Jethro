"""What suffices for one purpose need not suffice for another."""

from __future__ import annotations

import pytest

from jethro.errors import JethroError

SHIP, KEEP = "intent-ship", "intent-archive"
REALISED, AGAIN, OPEN, UNCERTAIN = "realised", "under_reconsideration", "open", "uncertain"


@pytest.fixture
def two(engine):
    """Three realised tasks in a chain, each bearing on two intents."""
    engine.add_participant("participant-ada", "Ada", "human")
    engine.add_intent(SHIP, "Ship it.", holder="participant-ada")
    engine.add_intent(KEEP, "Keep a record.", holder="participant-ada")
    for name in ("task-a", "task-b", "task-c"):
        engine.add_task(name, task_id=name)
        engine.set_pertinence(name, scope="*", status="pertinent", because="Needed.")
        for intent in (SHIP, KEEP):
            engine.relate("serves_intent", name, intent, reason="It is part of it.")
        engine.record_realisation(name, summary=f"{name} held.", because="Done.")
    engine.relate("depends_on", "task-b", "task-a", reason="B uses A.")
    engine.relate("depends_on", "task-c", "task-b", reason="C uses B.")
    return engine


def _in(engine, name="task-a", **context):
    return engine.realisation(name, **context)["status"]


def _notes(engine, task_id="task-a"):
    return engine.navigate(task_id)["reconsiderations"]


# Defect A


def test_new_evidence_in_the_same_words_is_kept(two):
    """Finding: the second piece of evidence was discarded because the reason was the same."""
    two.reconsider("task-a", because="The figures look wrong.", evidence=["finding-1"])
    again = two.reconsider("task-a", because="The figures look wrong.", evidence=["finding-2"])
    assert {note["task_id"]: note["evidence"] for note in again} == {
        name: ["finding-1", "finding-2"] for name in ("task-a", "task-b", "task-c")
    }
    note = _notes(two, "task-c")[0]
    assert note["origin"] == "jethro/task/task-a"
    assert [ground["evidence"] for ground in note["grounds"]] == [["finding-1"], ["finding-2"]]
    assert note["grounds"][0]["at"] < note["grounds"][1]["at"]
    # It accumulated in the notices that were open.
    assert len(two.store.load()["reconsiderations"]) == 3
    added = [event for event in two.history("task-a") if event["kind"] == "reconsideration_grounds_added"]
    assert [event["after"]["evidence"] for event in added] == [["finding-1"], ["finding-2"]]


def test_an_exact_repeat_changes_nothing_at_all(two):
    first = two.reconsider("task-a", because="Doubt.", evidence=["finding-1", "finding-2"])
    held = two.store.load()
    for evidence in (["finding-1", "finding-2"], ["finding-2"], ["finding-1", "finding-1"]):
        assert two.reconsider("task-a", because="Doubt.", evidence=evidence) == first
    assert two.store.load() == held
    # Also after it was answered: that evidence has been weighed.
    two.confirm("task-a", because="Looked into.")
    held = two.store.load()
    assert two.reconsider("task-a", because="Doubt.", evidence=["finding-1"]) == []
    assert two.store.load() == held
    # Taking it up again on purpose is an act, not a delivery.
    two.reopen("task-a", because="Doubt.", evidence=["finding-1"])
    assert _in(two) == AGAIN


def test_a_delivery_is_applied_once_and_its_id_is_not_reused(two):
    two.reconsider("task-a", because="Doubt.", delivery_id="delivery-1")
    two.confirm("task-a", because="It holds.")
    held = two.store.load()
    assert two.reconsider("task-a", because="Doubt.", delivery_id="delivery-1") == []
    assert two.store.load() == held
    with pytest.raises(JethroError) as raised:
        two.reconsider("task-a", because="Doubt.", evidence=["finding-9"], delivery_id="delivery-1")
    assert raised.value.code == "delivery.conflict"
    # With another id, the same words without evidence are a new occurrence.
    assert len(two.reconsider("task-a", because="Doubt.", delivery_id="delivery-2")) == 3


def test_later_evidence_asks_again_about_what_was_settled(two):
    two.reconsider("task-a", because="Doubt.", evidence=["finding-1"])
    two.confirm("task-b", because="B does not use that figure.")
    assert {note["task_id"] for note in two.reconsider("task-a", because="Doubt.", evidence=["finding-2"])} == {
        "task-a", "task-b", "task-c",
    }
    assert _notes(two, "task-b")[0]["evidence"] == ["finding-2"]
    rows = [row for row in two.store.load()["reconsiderations"].values() if row["task_id"] == "task-b"]
    assert [(row["status"], row["from_ground"], row["through_ground"]) for row in rows] == [
        ("confirmed", 1, 1), ("pertinent", 2, None),
    ]


def test_a_dependent_still_being_asked_keeps_one_notice_when_the_origin_is_asked_again(two):
    two.reconsider("task-a", because="First doubt.")
    two.record_realisation("task-a", summary="Redone.", because="Measured again.")
    two.reconsider("task-a", because="Second doubt.")
    notes = _notes(two, "task-b")
    assert len(notes) == 1 and notes[0]["because"] == "First doubt.; Second doubt."


# Defect B


def test_a_result_for_one_intent_leaves_the_others_question_open(two):
    """Finding: any new realisation settled the questions of every intent."""
    two.reconsider("task-a", because="Too slow to ship.", intent=SHIP)
    two.reconsider("task-a", because="The format is obsolete.", intent=KEEP)
    result = two.record_realisation("task-a", summary="Converted.", because="The format is current.", intent=KEEP)
    assert result["status"] == REALISED
    assert (_in(two, intent=KEEP), _in(two, intent=SHIP)) == (REALISED, AGAIN)
    assert [note["scope"] for note in _notes(two)] == [SHIP]
    # What rests on it is asked about in the shipping context only through its own notice.
    assert _in(two, "task-b", intent=SHIP) == AGAIN


def test_a_result_for_no_particular_purpose_does_not_settle_a_particular_question(two):
    two.reconsider("task-a", because="Too slow to ship.", intent=SHIP)
    two.record_realisation("task-a", summary="Tidied.", because="Tidier.")
    assert (_in(two), _in(two, intent=SHIP)) == (REALISED, AGAIN)
    with pytest.raises(JethroError) as raised:
        two.confirm("task-a", because="Fine.")
    assert raised.value.code == "reconsideration.missing" and SHIP in str(raised.value)
    assert _in(two, intent=SHIP) == AGAIN


def test_a_result_that_holds_everywhere_says_why_and_settles_every_question(two):
    two.reconsider("task-a", because="Too slow to ship.", intent=SHIP)
    two.reconsider("task-a", because="The format is obsolete.", intent=KEEP)
    two.reconsider("task-a", because="A general doubt.")
    why = "There is only one file, and it was replaced."
    two.record_realisation("task-a", summary="Replaced.", because="Done.", holds_everywhere_because=why)
    assert [_in(two), _in(two, intent=SHIP), _in(two, intent=KEEP)] == [REALISED] * 3
    assert not _notes(two)
    assert two.navigate("task-a")["sufficiency"][0]["holds_everywhere_because"] == why
    assert [event["after"].get("holds_everywhere_because") for event in two.history("task-a")
            if event["kind"] == "outcome_realised"] == [None, why]
    with pytest.raises(JethroError) as raised:
        two.record_realisation("task-a", summary="x", because="x", intent=SHIP, holds_everywhere_because="x")
    assert raised.value.code == "scope.mismatch"


def test_a_general_question_can_be_answered_for_one_intent(two):
    two.reconsider("task-a", because="A general doubt.", evidence=["finding-1"])
    two.confirm("task-a", because="Good enough to keep.", intent=KEEP)
    assert (_in(two), _in(two, intent=SHIP), _in(two, intent=KEEP)) == (AGAIN, AGAIN, REALISED)
    # What relied on it no longer needs a look for that intent, and still does for the other.
    assert (_in(two, "task-c", intent=KEEP), _in(two, "task-c", intent=SHIP)) == (UNCERTAIN, AGAIN)
    assert two.navigate("task-b", intent=KEEP)["dependencies"][0]["met"] is True
    assert two.navigate("task-b", intent=SHIP)["dependencies"][0]["met"] is False
    assert two.navigate("task-a", intent=KEEP)["reconsiderations"][0]["applies"] is False
    # Further evidence was not weighed by that answer.
    two.reconsider("task-a", because="A general doubt.", evidence=["finding-2"])
    assert (_in(two, intent=KEEP), _in(two, "task-c", intent=KEEP)) == (AGAIN, AGAIN)
    two.confirm("task-a", because="Now settled.")
    # Keeping has a judgement of its own, which the new evidence put in question. Nobody has answered for it.
    assert (_in(two), _in(two, intent=KEEP), _in(two, intent=SHIP)) == (REALISED, AGAIN, UNCERTAIN)
    two.confirm("task-a", because="It is the same file.", holds_everywhere_because="There is one file.")
    assert [_in(two, intent=intent) for intent in (KEEP, SHIP)] == [REALISED] * 2
    assert not _notes(two, "task-c")


def test_a_task_realised_for_one_intent_is_still_to_be_done_for_the_other(engine):
    engine.add_participant("participant-ada", "Ada", "human")
    engine.add_intent(SHIP, "Ship it.")
    engine.add_intent(KEEP, "Keep a record.")
    for name in ("task-a", "task-b"):
        engine.add_task(name, task_id=name)
        engine.set_pertinence(name, scope="*", status="pertinent", because="Needed.")
        engine.undertake(name, "participant-ada", because="Mine.")
    engine.relate("depends_on", "task-b", "task-a", reason="B uses A.")
    engine.record_realisation("task-a", summary="A draft.", because="A draft will do.", intent=KEEP)
    assert (_in(engine, intent=KEEP), _in(engine, intent=SHIP), _in(engine)) == (REALISED, OPEN, OPEN)
    ids = {view: {item["task_id"] for item in engine.project("actionable", intent=view)["items"]} for view in (KEEP, SHIP)}
    assert ids == {KEEP: {"task-b"}, SHIP: {"task-a"}}
    # Nothing was concluded for shipping, so there is nothing there to reconsider.
    with pytest.raises(JethroError) as raised:
        engine.reconsider("task-a", because="Doubt.", intent=SHIP)
    assert raised.value.code == "outcome.not_realised"


def test_a_condition_on_one_purpose_is_not_met_by_a_result_for_another(two):
    two.add_task("Announce it.", task_id="task-announce")
    for scope in (SHIP, KEEP):
        two.add_condition("task-announce", effect="become_pertinent", scope=scope, when_kind="dependency_realised",
                          ref="task-a", because="Then.")
    two.record_realisation("task-a", summary="Kept.", because="Kept.", intent=KEEP)
    assert {row["scope"] for row in two.navigate("task-announce")["pertinence"]} == {KEEP}


def test_result_evidence_and_sufficiency_are_separate_records(two):
    result = two.record_result("task-a", summary="A faster one.", because="Rewritten.", evidence=["run-77"])
    assert _in(two, intent=SHIP) == UNCERTAIN and result["id"] not in two.realisation("task-a")["evidence_ids"]
    seen = {row["id"]: row for row in two.navigate("task-a")["evidence"]}
    assert seen[result["id"]]["establishes_outcome"] is False and seen[result["id"]]["evidence"] == ["run-77"]
    two.record_sufficiency("task-a", result_id=result["id"], because="Fast enough.", intent=SHIP)
    rows = {row["scope"]: row for row in two.navigate("task-a")["sufficiency"]}
    assert rows[SHIP]["evidence_id"] == result["id"] != rows["*"]["evidence_id"]
    assert len(two.realisation("task-a")["evidence_ids"]) == 2
    with pytest.raises(JethroError) as raised:
        two.record_sufficiency("task-b", result_id=result["id"], because="x")
    assert raised.value.code == "result.task"
    with pytest.raises(JethroError):
        two.record_result("task-a", summary="x", because="x", evidence="finding-1")


def test_history_of_every_conclusion_stays(two):
    two.reopen("task-a", because="Doubt.", intent=SHIP)
    two.record_realisation("task-a", summary="For shipping.", because="Faster.", intent=SHIP)
    two.reopen("task-a", because="A wider doubt.")
    two.confirm("task-a", because="It holds.")
    history = two.realisation("task-a")["history"]
    assert [(row["status"], row.get("scope", "*")) for row in history] == [
        (REALISED, "*"), (REALISED, SHIP), (AGAIN, "*"), (REALISED, "*"),
    ]
    assert [row["summary"] for row in two.store.load()["results"].values() if row["task_id"] == "task-a"] == [
        "task-a held.", "For shipping.",
    ]


def test_random_decisions_never_settle_an_unrelated_question(two):
    """A model that keeps only the rules, compared after every step."""
    import random

    chance = random.Random(9)
    asked: dict[str, set] = {SHIP: set(), KEEP: set()}
    judged: set[str] = set()
    everywhere = False
    for step in range(200):
        intent = chance.choice([SHIP, KEEP])
        action = chance.choice(["ask", "confirm", "realise", "general", "everywhere"])
        if action == "ask":
            two.reconsider("task-a", because=chance.choice("xy"), evidence=[f"finding-{step}"], intent=intent)
            asked[intent].add(step)
        elif action == "confirm" and asked[intent]:
            two.confirm("task-a", because="r", intent=intent)
            judged.add(intent)
            asked[intent].clear()
        elif action == "realise":
            two.record_realisation("task-a", summary="s", because="r", intent=intent)
            judged.add(intent)
            asked[intent].clear()
        elif action == "general":
            two.record_realisation("task-a", summary="s", because="r")
            everywhere = False
        elif action == "everywhere" and chance.random() < 0.2:
            two.record_realisation("task-a", summary="s", because="r", holds_everywhere_because="One thing.")
            asked, everywhere = {SHIP: set(), KEEP: set()}, True
        for one in (SHIP, KEEP):
            assert _in(two, intent=one) == (
                AGAIN if asked[one] else REALISED if one in judged or everywhere else UNCERTAIN)
            held = [note for note in _notes(two) if note["scope"] == one]
            assert [set(note["evidence"]) for note in held] == ([{f"finding-{n}" for n in asked[one]}] if asked[one] else [])
        assert _in(two) == REALISED
