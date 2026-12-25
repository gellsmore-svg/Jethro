"""Who thought of the work, who suggested it, who took it on, who did it, who reported it, and who is calling."""

from __future__ import annotations

import pytest

from conftest import Clock

from jethro import Caller, Engine, JethroError, JsonStore

ADA, BEN, MIND = "participant-ada", "participant-ben", "participant-mind"


def _engine(store=None, caller=None) -> Engine:
    engine = Engine(store or JsonStore(), clock=Clock(), caller=caller)
    if store is None:
        for name, kind in ((ADA, "human"), (BEN, "human"), (MIND, "digital_mind")):
            engine.add_participant(name, name, kind)
    return engine


def test_each_role_is_recorded_apart():
    engine = _engine()
    engine.add_task("Check the data.", task_id="task-a", basis="inferred", projected_by=MIND)
    engine.set_pertinence("task-a", participant=ADA, status="pertinent", because="Ada holds the data.")
    engine.propose_for("task-a", ADA, because="Ada holds the data.", proposed_by=MIND)
    engine.undertake("task-a", BEN, because="Ben has time.")
    work = engine.begin("task-a", BEN, because="Started.")
    engine.record_result("task-a", summary="Sound.", because="Checked.", execution_ids=[work["id"]], reported_by=BEN)
    seen = engine.explain("task-a", participant=ADA)
    assert seen["why_it_exists"]["projected_by"] == MIND
    assert [(row["participant_id"], row["proposed_by"]) for row in seen["recommended_to"]] == [(ADA, MIND)]
    assert [row["participant_id"] for row in seen["undertaken_by"]] == [BEN]
    assert seen["realisation"]["other_evidence"][0]["reported_by"] == BEN
    # Work projected for Ada, and suggested to Ada, is still not Ada's.
    assert engine.project("undertaken", participant=ADA)["items"] == []
    assert [row["aspect"] for row in engine.project("all", participant=ADA)["items"][0]["aspects"]] == [
        "pertinent", "suggested",
    ]


def test_a_bound_caller_speaks_only_for_itself():
    store = _engine().store
    mind = _engine(store, Caller(MIND, "this process hosts the mind"))
    mind.add_task("Reply.", task_id="task-a", basis="recommended")
    mind.propose_for("task-a", ADA, because="Ada knows them.")
    refused = [
        lambda: mind.undertake("task-a", ADA, because="Ada will."),
        lambda: mind.relate("undertaken_by", "task-a", ADA, reason="Ada will."),
        lambda: mind.record_result("task-a", summary="Done.", because="Ada did.", reported_by=ADA),
        lambda: mind.propose_for("task-a", BEN, because="Ada thinks so.", proposed_by=ADA),
        lambda: mind.add_task("Another.", projected_by=ADA),
        lambda: mind.delegate("task-a", BEN, "A part.", because="Ben should."),
    ]
    ada = _engine(store, Caller(ADA, "local login"))
    ada.undertake("task-a", ADA, because="I will.")
    ada.begin("task-a", ADA, because="Started.")
    refused += [
        lambda: mind.release("task-a", ADA, because="Not needed."),
        lambda: mind.pause("task-a", ADA, because="Later."),
        lambda: mind.finish("task-a", ADA, because="Enough."),
        lambda: mind.retire_relationship(
            next(row["id"] for row in store.load()["relationships"].values() if row["kind"] == "undertaken_by"),
            reason="Not needed.",
        ),
    ]
    held = store.load()
    for attempt in refused:
        with pytest.raises(JethroError) as raised:
            attempt()
        assert raised.value.code == "authority.caller"
    assert store.load() == held
    # The mind did not name itself. It was known.
    card = ada.navigate("task-a")
    assert card["task"]["origin"]["projected_by"] == MIND
    by = {event["kind"]: event["by"] for event in card["history"]}
    assert by["task_created"] == {"participant_id": MIND, "established_by": "this process hosts the mind"}
    assert by["commitment_undertaken"] == {"participant_id": ADA, "established_by": "local login"}


def test_acting_for_someone_needs_their_leave_and_shows():
    store = _engine().store
    clerk = _engine(store, Caller(BEN, "local login", may_act_for={ADA}))
    clerk.add_task("Reply.", task_id="task-a")
    clerk.undertake("task-a", ADA, because="Ada asked me to say so.")
    event = clerk.history("task-a")[-1]
    assert (event["after"]["target"], event["by"]["participant_id"]) == (ADA, BEN)
    with pytest.raises(JethroError):
        Caller(ADA, " ")


def test_an_engine_without_a_caller_claims_none():
    engine = _engine()
    engine.add_task("Reply.", task_id="task-a")
    assert "by" not in engine.history("task-a")[0]


def _work(engine, name="task-a"):
    engine.add_task(name, task_id=name)
    engine.set_pertinence(name, scope="*", status="pertinent", because="Needed.")
    for who in (ADA, BEN, MIND):
        engine.undertake(name, who, because="Mine.")


def test_several_participants_work_without_overwriting_each_other():
    engine = _engine()
    _work(engine)
    ada = engine.begin("task-a", ADA, because="Reading.")
    ben = engine.begin("task-a", BEN, because="Reading too.", joins=ada["id"])
    # Cooperation is not repetition. Independent work that nobody meant to repeat is pointed out.
    assert ben["redundancy"] is None and ada["redundancy"] is None
    mind = engine.begin("task-a", MIND, because="Computing.")
    engine.pause("task-a", ADA, because="Lunch.")
    engine.finish("task-a", BEN, because="Read.")
    engine.finish("task-a", ADA, because="Enough.")
    later = engine.begin("task-a", ADA, because="Reading again.")
    rows = {row["id"]: row for row in engine.navigate("task-a")["executions"]}
    assert {key: (row["participant_id"], row["status"]) for key, row in rows.items()} == {
        ada["id"]: (ADA, "finished"), ben["id"]: (BEN, "finished"),
        mind["id"]: (MIND, "in_progress"), later["id"]: (ADA, "in_progress"),
    }
    assert rows[ada["id"]]["with"] == [ben["id"]] and rows[ben["id"]]["with"] == [ada["id"]]
    assert rows[mind["id"]]["with"] == rows[later["id"]]["with"] == []
    assert rows[mind["id"]]["redundancy"] == "unintentional"

    shared = engine.record_realisation(
        "task-a", summary="Read by both.", because="Agreed.", execution_ids=[ada["id"], ben["id"]], reported_by=ADA,
    )
    alone = engine.record_result("task-a", summary="Computed.", because="Finished.", execution_ids=[mind["id"]],
                                 reported_by=MIND)
    evidence = {row["id"]: row for row in engine.navigate("task-a")["evidence"]}
    assert evidence[shared["evidence_id"]]["execution_ids"] == [ada["id"], ben["id"]]
    assert evidence[alone["id"]]["execution_ids"] == [mind["id"]]
    kinds = [event["after"].get("status") for event in engine.history("task-a") if event["kind"].startswith("execution")]
    assert kinds == ["in_progress"] * 3 + ["paused", "finished", "finished", "in_progress"]


def test_an_execution_of_another_task_cannot_be_borrowed():
    engine = _engine()
    _work(engine)
    _work(engine, "task-b")
    other = engine.begin("task-b", ADA, because="Started.")
    for attempt in (
        lambda: engine.begin("task-a", ADA, because="x", joins=other["id"]),
        lambda: engine.record_result("task-a", summary="x", because="x", execution_ids=[other["id"]]),
    ):
        with pytest.raises(JethroError) as raised:
            attempt()
        assert raised.value.code == "execution.task"
    with pytest.raises(JethroError) as raised:
        engine.finish("task-a", BEN, because="Nothing began.")
    assert raised.value.code == "execution.missing"
