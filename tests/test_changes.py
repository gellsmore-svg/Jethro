"""A change that was delivered twice, late, out of order or under another change's id. Nothing moves back."""

from __future__ import annotations

import itertools
import random

import pytest

from conftest import Clock

from jethro import Engine, JethroError, JsonStore

BELIEF = "abigail:mind-1/memory/u-1"
AGAIN = "under_reconsideration"


@pytest.fixture(params=["json", "tirzah"])
def held(request, tmp_path):
    if request.param == "json":
        store = JsonStore(tmp_path / "w.json")
    else:
        pytest.importorskip("tirzah.record_log")
        from jethro.tirzah_store import TirzahStore

        store = TirzahStore(tmp_path / "log")
    engine = Engine(store, clock=Clock())
    for name in ("task-a", "task-b"):
        engine.add_task(name, task_id=name)
        engine.record_realisation(name, summary="Held.", because="Done.")
    engine.relate("depends_on", "task-b", "task-a", reason="B uses A.")
    engine.rest_on("task-a", f"{BELIEF}@1", because="It assumes this.")
    yield engine
    from jethro.migration import open_store

    assert open_store(store.path).load() == engine.store.load()  # what was saved is what was shown


def _now(engine):
    record = engine.look_up(BELIEF)["record"]
    return record["revision"], record["order_known"], record["could_be"]


def _asked(found):
    return {note["task_id"] for note in found["reconsiderations"]}


def _code(call, *args, **kwargs):
    with pytest.raises(JethroError) as raised:
        call(*args, **kwargs)
    return raised.value.code


def test_a_replay_does_not_move_the_current_revision_back(held):
    """Finding: 1 was relied on, 2 and 3 were announced, 2 arrived again, and 2 became current."""
    assert _now(held) == ("1", True, [])
    two = dict(because="Corrected.", follows="1", delivery_id="d-2")
    held.reference_changed(f"{BELIEF}@2", **two)
    held.reference_changed(f"{BELIEF}@3", because="Corrected again.", follows="2", delivery_id="d-3")
    before = held.store.load()
    for again in (two, {**two, "delivery_id": None}):
        assert held.reference_changed(f"{BELIEF}@2", **again)["what"] == "repeated"
        assert _now(held) == ("3", True, [])
    assert held.store.load() == before


def test_one_delivery_id_does_not_pass_for_two_revisions(held):
    """Finding: the second revision was taken as current under the first one's id."""
    held.reference_changed(f"{BELIEF}@2", because="Corrected.", delivery_id="d-2")
    before = held.store.load()
    for other in ({"reference": f"{BELIEF}@3"}, {"reference": f"{BELIEF}@2", "evidence": ["e-1"]},
                  {"reference": f"{BELIEF}@2", "aspects": ["date"]}, {"reference": "abigail:mind-2/memory/u-1@2"}):
        assert _code(held.reference_changed, because="Corrected.", delivery_id="d-2", **other) == "delivery.conflict"
    assert held.store.load() == before


def test_a_late_change_is_kept_and_asks_only_about_evidence_nobody_weighed(held):
    held.reference_changed(f"{BELIEF}@3", because="Corrected twice.", follows="2", evidence=["e-3"])
    held.confirm("task-a", because="It holds under the third.")
    late = held.reference_changed(f"{BELIEF}@2", because="Corrected once.", follows="1")
    assert (late["what"], late["reconsiderations"], _now(held)) == ("earlier", [], ("3", True, []))
    assert [row["revision"] for row in held.look_up(BELIEF)["revisions"]] == ["1", "3", "2"]
    # The same late change, with something that nobody has seen yet.
    late = held.reference_changed(f"{BELIEF}@2", because="Corrected once.", evidence=["e-2"])
    assert (late["what"], _asked(late), _now(held)) == ("asked", {"task-a", "task-b"}, ("3", True, []))


def test_the_order_is_never_guessed(held):
    """Neither the identifiers nor the arrival say which revision came later."""
    held.reference_changed(f"{BELIEF}@9", because="Changed.", follows="1")
    found = held.reference_changed(f"{BELIEF}@10", because="Changed.")
    assert found["current"] == {"ref": f"{BELIEF}@10", "revision": "10", "order_known": False, "could_be": ["9", "10"]}
    # Its owner says: 10 came first.
    assert held.state_history(BELIEF, ["1", "10", "9"], because="The mind's own history.")["revision"] == "9"
    assert _now(held) == ("9", True, [])
    before = held.store.load()
    assert _code(held.state_history, BELIEF, ["9", "10"], because="x") == "reference.order"
    assert _code(held.reference_changed, f"{BELIEF}@1", because="x", follows="9") == "reference.order"
    assert _code(held.reference_changed, BELIEF, because="x", counted=True) == "reference.order"
    assert held.store.load() == before


def test_counted_revisions_order_themselves_as_numbers(held):
    for revision in ("9", "10", "2"):
        found = held.reference_changed(f"{BELIEF}@{revision}", because="Changed.", counted=True)
    assert found["what"] == "earlier" and _now(held) == ("10", True, [])


def test_work_that_already_relies_on_a_later_revision_is_not_asked(held):
    held.reference_changed(f"{BELIEF}@3", because="Changed.", follows="1")
    held.confirm("task-a", because="Holds.")
    held.rest_on("task-a", f"{BELIEF}@3", because="Read again.")
    found = held.reference_changed(f"{BELIEF}@3", because="Announced elsewhere.", evidence=["e-9"])
    assert found["reconsiderations"] == [] and found["what"] == "untouched"


@pytest.mark.parametrize("seed", range(8))
def test_any_order_of_delivery_ends_in_the_same_place(seed):
    """Five changes, each delivered up to three times in random order: one current revision, one ground for each."""
    chance = random.Random(seed)
    changes = [dict(reference=f"{BELIEF}@r{n}", because=f"Change {n}.", follows=f"r{n - 1}" if n > 1 else "1",
                    evidence=[f"e-{n}"], delivery_id=f"d-{n}") for n in range(1, 6)]
    engine = Engine(JsonStore(), clock=Clock())
    engine.add_task("A.", task_id="task-a")
    engine.record_realisation("task-a", summary="Held.", because="Done.")
    engine.rest_on("task-a", f"{BELIEF}@1", because="It assumes this.")
    sent = list(itertools.chain.from_iterable([change] * chance.randint(1, 3) for change in changes))
    chance.shuffle(sent)
    for change in sent:
        engine.reference_changed(**change)
    assert _now(engine) == ("r5", True, [])
    note = engine.explain("task-a")["being_reconsidered"][0]
    assert sorted(note["evidence"]) == [f"e-{n}" for n in range(1, 6)]
    assert len(engine.store.load()["grounds"]) == 5


def test_the_same_identifier_in_two_minds_is_two_things(held):
    other = "abigail:mind-2/memory/u-1"
    held.rest_on("task-b", f"{other}@1", because="The other mind says so.")
    assert _asked(held.reference_changed(f"{other}@2", because="Corrected.")) == {"task-b"}
    # Leaving out the mind is not a match. It is a question.
    found = held.reference_changed("abigail/memory/u-1@2", because="Corrected.")
    assert found["known"] is False and sorted(found["may_be"]) == [BELIEF, other]


def test_what_0_4_kept_without_a_mind_is_completed_by_someone_who_knows(held):
    held.rest_on("task-b", "abigail:memory:u-1@1", because="Written the old way.")
    early = dict(reference="abigail:memory:u-1@1b", because="Corrected.", follows="1", delivery_id="d-early")
    assert held.reference_changed(**early)["what"] == "asked"
    held.confirm("task-b", because="Holds.")
    held.state_instance("abigail", "mind-1", because="This workspace serves one mind.")
    assert held.reference_changed(**early)["what"] == "repeated"  # delivered under the incomplete name
    # What was reported under one name is now asked of the task that used the other.
    assert _now(held) == ("1b", True, [])
    assert held.realisation("task-a")["status"] == AGAIN
    assert [row["because"] for row in held.explain("task-a")["being_reconsidered"]] == ["Corrected."]
    held.confirm("task-a", because="Holds.")
    # B uses A, so it was asked too. It also rests on the thing itself, so A's answer is not enough for it.
    assert held.realisation("task-b")["status"] == AGAIN
    held.confirm("task-b", because="Holds.")
    # The old record and the full one name one thing, and a change reaches both tasks.
    assert {row["task"] for row in held.look_up(BELIEF)["tasks"]} == {"jethro/task/task-a", "jethro/task/task-b"}
    found = held.reference_changed("abigail:memory:u-1@2", because="Corrected.")
    assert found["reference"] == f"{BELIEF}@2" and _asked(found) == {"task-a", "task-b"}
    assert _code(held.state_instance, "abigail", "mind-2", because="x") == "reference.instance"


def test_a_change_to_an_unknown_thing_is_taken_when_a_task_comes_to_rest_on_it(held):
    sent = dict(reference="ed/passage/p-1@2", because="Corrected.", delivery_id="d-9")
    assert held.reference_changed(**sent)["what"] == "unknown"
    before = held.store.load()
    assert held.reference_changed(**sent)["what"] == "unknown" and held.store.load() == before
    held.rest_on("task-b", "ed/passage/p-1@1", because="It quotes it.")
    assert _asked(held.reference_changed(**sent)) == {"task-b"}
    assert held.reference_changed(**sent)["what"] == "repeated"
