"""Reconsideration travels as far as reliance does, and is not invalidation."""

from __future__ import annotations

import pytest

from jethro.errors import JethroError


def _setup(engine):
    engine.add_participant("participant-ada", "Ada", "human")
    engine.add_participant("participant-mind", "Mind", "digital_mind")
    engine.add_intent("intent-ship", "Ship it.", holder="participant-ada")
    engine.add_intent("intent-archive", "Keep a record.", holder="participant-ada")
    engine.add_circumstance("circumstance-audit", "An audit is under way.")


def _done(engine, *names):
    for name in names:
        engine.add_task(name, task_id=name)
        engine.set_pertinence(name, scope="*", status="pertinent", because="Needed.")
        engine.undertake(name, "participant-ada", because="Accepted.")
        engine.record_realisation(name, summary=f"{name} held.", because="Done.")


def _enable(engine, *pairs, **kwargs):
    return [
        engine.relate("enables", a, b, reason=f"{a} makes {b} possible.", blocking=True, **kwargs) for a, b in pairs
    ]


def _standings(engine, *names, **context):
    return [engine.realisation(name, **context)["status"] for name in names]


def _open(engine):
    return {
        note["task_id"]: note for note in engine.store.load()["reconsiderations"].values()
        if note["status"] == "pertinent"
    }


REALISED, AGAIN = "realised", "under_reconsideration"


def test_the_whole_chain_is_reached_and_history_stays(engine):
    """Finding: A and B were reconsidered, and C stayed realised."""
    _setup(engine)
    _done(engine, "task-a", "task-b", "task-c", "task-other")
    first, second = _enable(engine, ("task-a", "task-b"), ("task-b", "task-c"))
    engine.reopen("task-a", because="The measurement was wrong.")
    assert _standings(engine, "task-a", "task-b", "task-c", "task-other") == [AGAIN, AGAIN, AGAIN, REALISED]
    # Only the task that was reopened has a changed record. The rest have a reason to be looked at.
    assert engine.realisation("task-c")["recorded_status"] == REALISED
    assert engine.realisation("task-c")["history"][0]["status"] == REALISED
    seen = engine.explain("task-c")["being_reconsidered"][0]
    assert seen["path"] == ["task-a", "task-b", "task-c"]
    assert seen["relationship_ids"] == [first["id"], second["id"]]
    assert seen["because"] == "The measurement was wrong."
    text = " ".join(engine.navigate("task-c")["actionability"]["because"])
    assert "task-a -> task-b -> task-c" in text
    assert {item["task_id"] for item in engine.project("reconsideration")["items"]} == {"task-a", "task-b", "task-c"}
    assert len(engine.store.load()["tasks"]) == 4


def test_realising_again_settles_a_task_and_leaves_its_dependents_to_be_looked_at(engine):
    _setup(engine)
    _done(engine, "task-a", "task-b", "task-c")
    _enable(engine, ("task-a", "task-b"), ("task-b", "task-c"))
    engine.reopen("task-a", because="New evidence.")
    assert engine.navigate("task-b")["actionability"]["waiting"] is True
    result = engine.record_realisation("task-a", summary="A different result.", because="Measured again.")
    assert result["status"] == REALISED
    assert _standings(engine, "task-a", "task-b", "task-c") == [REALISED, AGAIN, AGAIN]
    assert engine.navigate("task-b")["actionability"]["actionable"] is True
    engine.record_realisation("task-b", summary="Rebuilt.", because="On the new result.")
    engine.record_realisation("task-c", summary="Rebuilt.", because="On the new result.")
    assert _standings(engine, "task-a", "task-b", "task-c") == [REALISED] * 3


def test_confirming_the_origin_withdraws_what_followed_from_it(engine):
    _setup(engine)
    _done(engine, "task-a", "task-b", "task-c")
    _enable(engine, ("task-a", "task-b"), ("task-b", "task-c"))
    engine.reopen("task-a", because="A doubt.")
    evidence = engine.realisation("task-a")["evidence_ids"]
    engine.confirm("task-a", because="The doubt was mistaken.")
    assert _standings(engine, "task-a", "task-b", "task-c") == [REALISED] * 3
    assert engine.realisation("task-a")["evidence_ids"] == evidence
    assert [row["status"] for row in engine.realisation("task-a")["history"]] == [REALISED, AGAIN, REALISED]
    closed = {row["task_id"]: row["status"] for row in engine.store.load()["reconsiderations"].values()}
    assert closed == {"task-a": "confirmed", "task-b": "withdrawn", "task-c": "withdrawn"}
    with pytest.raises(JethroError) as raised:
        engine.confirm("task-a", because="Again.")
    assert raised.value.code == "reconsideration.missing"


def test_a_diamond_gets_one_notice_and_keeps_it_while_any_path_is_open(engine):
    _setup(engine)
    _done(engine, "task-a", "task-b", "task-c", "task-d", "task-e")
    _enable(engine, ("task-a", "task-b"), ("task-a", "task-c"), ("task-b", "task-d"), ("task-c", "task-d"),
            ("task-d", "task-e"))
    engine.reopen("task-a", because="New evidence.")
    notices = _open(engine)
    assert len(notices) == len(engine.store.load()["reconsiderations"]) == 5
    assert sorted(notices["task-d"]["reached_from"]) == ["task-b", "task-c"]
    engine.confirm("task-b", because="B does not use the affected part.")
    assert set(_open(engine)) == {"task-a", "task-c", "task-d", "task-e"}
    engine.confirm("task-c", because="Nor does C.")
    assert set(_open(engine)) == {"task-a"}
    assert _standings(engine, "task-d", "task-e") == [REALISED, REALISED]


def test_a_cycle_and_a_repeated_reason_add_nothing(engine):
    _setup(engine)
    _done(engine, "task-a", "task-b", "task-c")
    _enable(engine, ("task-a", "task-b"), ("task-b", "task-c"), ("task-c", "task-a"))
    engine.reconsider("task-a", because="New evidence.")
    assert len(engine.store.load()["reconsiderations"]) == 3
    engine.confirm("task-c", because="C still holds.")
    again = engine.reconsider("task-a", because="New evidence.")
    assert {note["task_id"] for note in again} == {"task-a", "task-b"}
    assert len(engine.store.load()["reconsiderations"]) == 3
    # A different reason is a new question, also for a task that was settled.
    engine.reconsider("task-a", because="Something else.")
    assert set(_open(engine)) == {"task-a", "task-b", "task-c"}
    assert len(engine.store.load()["reconsiderations"]) == 4


def test_a_repeated_delivery_reconsiders_once(engine):
    _setup(engine)
    _done(engine, "task-a", "task-b")
    _enable(engine, ("task-a", "task-b"))
    engine.add_condition("task-a", effect="reopen", scope="intent-ship", when_kind="information", name="recall",
                         because="A recall matters to shipping.", recurring=True)
    for _ in range(3):
        engine.apply_event(kind="information", name="recall", because="Recalled.", delivery_id="delivery-1")
    engine.apply_event(kind="information", name="recall", because="Recalled.", delivery_id="delivery-2")
    assert len(engine.store.load()["reconsiderations"]) == 2
    # The condition's own context is kept.
    assert _standings(engine, "task-a", "task-b") == [REALISED, REALISED]
    assert _standings(engine, "task-a", "task-b", intent="intent-ship") == [AGAIN, AGAIN]


def test_one_context_can_reconsider_what_another_still_relies_on(engine):
    _setup(engine)
    _done(engine, "task-a", "task-b")
    _enable(engine, ("task-a", "task-b"))
    engine.reopen("task-a", because="Not good enough to ship.", intent="intent-ship",
                  circumstances=["circumstance-audit"])
    ship = {"intent": "intent-ship", "circumstances": ["circumstance-audit"]}
    assert _standings(engine, "task-a", "task-b", **ship) == [AGAIN, AGAIN]
    for other in ({}, {"participant": "participant-ada"}):
        assert _standings(engine, "task-a", "task-b", **other) == [REALISED, REALISED]
    for other in ({"intent": "intent-ship"}, {"intent": "intent-archive"}):  # no question is open, and none was judged
        assert _standings(engine, "task-a", "task-b", **other) == ["uncertain", "uncertain"]
    assert engine.navigate("task-b")["dependencies"][0]["met"] is True
    assert engine.navigate("task-b", **ship)["dependencies"][0]["met"] is False
    assert engine.navigate("task-b")["reconsiderations"][0]["applies"] is False
    assert not engine.project("reconsideration", intent="intent-archive")["items"]
    assert len(engine.project("reconsideration", **ship)["items"]) == 2
    engine.confirm("task-a", because="It is good enough.", **ship)
    assert _standings(engine, "task-a", "task-b", **ship) == [REALISED, "uncertain"]


def test_only_reliance_carries_it(engine):
    _setup(engine)
    _done(engine, "task-a", "task-helped", "task-after", "task-inactive", "task-downstream")
    engine.relate("enables", "task-a", "task-helped", reason="Helpful, not needed.")
    engine.relate("depends_on", "task-after", "task-a", reason="Same room.", detail={"reliance": "order_only"})
    engine.relate("depends_on", "task-inactive", "task-a", reason="Not yet.", detail={"active": False})
    engine.add_task("Not done.", task_id="task-open")
    engine.relate("depends_on", "task-open", "task-a", reason="Needs A.")
    engine.relate("depends_on", "task-downstream", "task-open", reason="Needs it.")
    engine.reconsider("task-a", because="New evidence.", evidence=["finding-12"])
    # The open task was never concluded. The realised task beyond it still relies on A.
    assert set(_open(engine)) == {"task-a", "task-downstream"}
    assert engine.navigate("task-a")["reconsiderations"][0]["evidence"] == ["finding-12"]
    assert engine.realisation("task-a")["recorded_status"] == REALISED
    assert "dependency_reconsidered" in [event["kind"] for event in engine.history("task-open")]
    with pytest.raises(JethroError) as raised:
        engine.relate("depends_on", "task-open", "task-after", reason="x", detail={"reliance": "maybe"})
    assert raised.value.code == "relation.reliance"


def test_two_origins_are_two_questions(engine):
    _setup(engine)
    _done(engine, "task-a", "task-b", "task-c")
    _enable(engine, ("task-a", "task-c"), ("task-b", "task-c"))
    engine.reconsider("task-a", because="Doubt about A.")
    engine.reconsider("task-b", because="Doubt about B.")
    engine.confirm("task-a", because="A holds.")
    assert _standings(engine, "task-a", "task-b", "task-c") == [REALISED, AGAIN, AGAIN]
    engine.confirm("task-b", because="B holds.")
    assert _standings(engine, "task-c") == [REALISED]


def test_an_unrealised_or_superseded_task_is_not_reconsidered(engine):
    _setup(engine)
    _done(engine, "task-a")
    engine.add_task("Open.", task_id="task-open")
    engine.supersede("task-a", because="Replaced.")
    for name, code in (("task-open", "outcome.not_realised"), ("task-a", "outcome.superseded")):
        with pytest.raises(JethroError) as raised:
            engine.reconsider(name, because="Why not.")
        assert raised.value.code == code


def test_a_very_deep_and_a_wide_network(engine):
    count = 3000
    _setup(engine)
    with engine.batch():
        for number in range(count):
            engine.add_task(f"{number}", task_id=f"task-{number}")
        for number in range(count):
            engine.record_realisation(f"task-{number}", summary="Held.", because="Done.")
        workspace = engine._load()
        for number in range(1, count):
            # The first half is one chain. The rest all rely on its last task.
            before = number - 1 if number < count // 2 else count // 2 - 1
            engine._relationship(workspace, "depends_on", f"task-{number}", f"task-{before}", "Needs it.")
    notes = engine.reconsider("task-0", because="New evidence.")
    assert len(notes) == count
    assert len(engine.navigate(f"task-{count - 1}")["reconsiderations"][0]["path"]) == count // 2 + 1
    # Each notice holds its own step, not the path so far.
    assert max(len(note["via"]) for note in notes) == 2
    engine.confirm("task-0", because="It holds.")
    assert not engine.project("reconsideration")["items"]


def test_a_card_pages_a_long_history(engine):
    _setup(engine)
    _done(engine, "task-a")
    for number in range(60):
        engine.reopen("task-a", because=f"Doubt {number}.")
        engine.record_realisation("task-a", summary=f"Held {number}.", because=f"Checked {number}.")
    card = engine.navigate("task-a", history_limit=5)
    assert len(card["history"]) == len(card["historical_outcomes"]) == 5
    assert card["historical_outcomes_total"] == 121
    assert card["history"][-1] == engine.history("task-a")[-1]
    assert engine.history("task-a", limit=3, offset=2) == engine.history("task-a")[2:5]
