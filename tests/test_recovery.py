"""One component commits, and the process stops before the other hears of it. Nothing is lost or done twice."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from conftest import Clock

from jethro import Engine, JethroError, JsonStore

SOURCE = "abigail:mind-1"
FACT = f"{SOURCE}/memory/u-1"


def _code(call, *args, **kwargs):
    with pytest.raises(JethroError) as raised:
        call(*args, **kwargs)
    return raised.value.code


def _change(revision, follows, **extra):
    return {"operation": "reference_changed", "arguments": {
        "reference": f"{FACT}@{revision}", "follows": follows, "because": "Corrected.", "delivery_id": f"d-{revision}", **extra}}


@pytest.fixture
def engine(tmp_path):
    engine = Engine(JsonStore(tmp_path / "w.json"), clock=Clock())
    engine.add_task("A.", task_id="task-a")
    engine.record_realisation("task-a", summary="Held.", because="Done.")
    engine.rest_on("task-a", f"{FACT}@1", because="It assumes this.")
    return engine


def test_the_changes_and_the_position_are_saved_together(engine):
    assert engine.feed(SOURCE)["position"] is None
    first = dict(changes=[_change("2", "1"), _change("3", "2")], after=None, through={"revision": 3, "commit": "c-3"})
    revision = engine.store.load()["revision"]
    told = engine.take_up(SOURCE, **first)
    assert told["applied"] and [row["what"] for row in told["results"]] == ["asked", "asked"]
    assert engine.store.load()["revision"] == revision + 1
    assert engine.feed(SOURCE)["position"] == first["through"]
    held = engine.store.load()
    # The answer was lost, and the caller sends the run again.
    assert engine.take_up(SOURCE, **first) == {"source": SOURCE, "applied": False, "position": first["through"], "results": []}
    assert engine.store.load() == held


def test_a_gap_or_a_bad_change_stops_the_whole_run(engine):
    engine.take_up(SOURCE, [_change("2", "1")], after=None, through=2)
    before = engine.store.load()
    assert _code(engine.take_up, SOURCE, [_change("4", "3")], after=3, through=4) == "feed.position"
    bad = {"operation": "reference_changed", "arguments": {"reference": "nonsense", "because": "x", "delivery_id": "d-x"}}
    assert _code(engine.take_up, SOURCE, [_change("3", "2"), bad], after=2, through=4) == "reference.shape"
    for wrong in ({"operation": "undertake", "arguments": {"delivery_id": "d"}},
                  {"operation": "reconsider", "arguments": {"task_id": "task-a", "because": "x"}},
                  {"operation": "reconsider", "arguments": {"delivery_id": "d", "nonsense": 1}}, {"arguments": {}}):
        assert _code(engine.take_up, SOURCE, [_change("3", "2"), wrong], after=2, through=4) == "feed.change"
    assert engine.store.load() == before
    # And the refused run left nothing behind in this engine.
    engine.take_up(SOURCE, [_change("3", "2")], after=2, through=3)
    assert engine.look_up(FACT)["record"]["revision"] == "3"


def test_what_was_missed_is_found_without_the_changes(engine):
    engine.take_up(SOURCE, [], after=None, through=1)
    engine.rest_on("task-a", f"{SOURCE}/memory/u-2@1", because="It assumes this too.")
    engine.rest_on("task-a", "ed/passage/p-1@1", because="It quotes it.")
    before = engine.store.load()
    now = {FACT: "4", f"{SOURCE}/memory/u-2": None, f"{SOURCE}/memory/u-9": "1"}
    found = engine.unapplied(SOURCE, now)
    assert engine.store.load() == before
    assert (found["behind"], found["gone"]) == (
        [{"ref": FACT, "known": "1", "current": "4"}], [f"{SOURCE}/memory/u-2"])
    done = engine.reconcile(SOURCE, now, position=9, because="The mind was restored.")
    assert done["asked"] == ["task-a"] and engine.feed(SOURCE)["position"] == 9
    because = engine.explain("task-a")["being_reconsidered"]
    assert {row["because"] for row in because} == {"The mind was restored.", "The mind was restored. It is no longer held."}
    held = engine.store.load()["grounds"]
    assert engine.reconcile(SOURCE, now, position=9, because="Again.")["asked"] == []
    assert engine.store.load()["grounds"] == held
    assert _code(engine.unapplied, SOURCE, {"ed/passage/p-1": "1"}) == "feed.source"


def test_a_restored_source_can_hold_an_earlier_revision(engine):
    """Only its owner can take a revision back. Then that is the current one, and work that relied on a later one is asked."""
    engine.take_up(SOURCE, [_change("2", "1"), _change("3", "2")], after=None, through=3)
    engine.confirm("task-a", because="Holds.")
    done = engine.reconcile(SOURCE, {FACT: "2"}, position=2, because="The mind was restored from a copy.")
    assert ([row["current"] for row in done["behind"]], done["asked"]) == (["2"], ["task-a"])
    assert engine.look_up(FACT)["record"]["revision"] == "2"
    assert engine.unapplied(SOURCE, {FACT: "2"})["in_step"] == 1
    # A late echo of the lost revision changes nothing, and the next real one follows from here.
    assert engine.reference_changed(f"{FACT}@3", because="Corrected.")["current"]["revision"] == "2"
    found = engine.reference_changed(f"{FACT}@4", because="Corrected.", follows="2")
    assert found["current"]["revision"] == "4" and found["current"]["order_known"]


def test_another_component_can_follow_this_workspace(engine):
    page = engine.changes(limit=2)
    assert len(page["changes"]) == 2 and not page["complete"]
    seen = list(page["changes"])
    while not page["complete"]:
        page = engine.changes(after=page["position"], limit=2)
        seen += page["changes"]
    assert [event["id"] for event in seen] == [event["id"] for event in engine.store.load()["events"]]
    empty = engine.changes(after=page["position"])
    assert (empty["changes"], empty["position"], empty["complete"]) == ([], page["position"], True)
    engine.reconsider("task-a", because="Doubt.")
    assert engine.changes(after=page["position"])["changes"][0]["task"] == "jethro/task/task-a"
    assert _code(engine.changes, after="event-none") == "feed.position"


# Two stores, two commits, and a process that stops between them


@pytest.fixture
def both(tmp_path):
    pytest.importorskip("tirzah.record_log")
    sys.path.insert(0, str(Path(__file__).parent / "fixtures"))
    import mind

    log = mind.own_log(tmp_path)
    log.create_instance(mind.MIND, config={"consumer": "test"}, authority="abigail")
    mind.believe(log, "u-1", "The first reading.")
    (tmp_path / "jethro").mkdir()
    engine = mind.host(tmp_path)
    engine.add_participant("participant-mind", "Mind", "digital_mind")
    for name in ("task-a", "task-b"):
        engine.add_task(name, task_id=name)
        engine.record_realisation(name, summary="Held.", because="Done.")
    engine.relate("depends_on", "task-b", "task-a", reason="B uses A.")
    engine.rest_on("task-a", f"{FACT}@1", because="It assumes this.")
    mind.tell(log, engine)
    return mind, tmp_path


def _run(root, stop):
    path = os.pathsep.join(sys.path)
    return subprocess.run([sys.executable, str(Path(__file__).parent / "fixtures" / "mind.py"), str(root), stop],
                          capture_output=True, text=True, env={**os.environ, "PYTHONPATH": path})


def _seen(engine):
    held = engine.store.load()
    return (
        engine.look_up(FACT)["record"]["revision"], engine.look_up(FACT)["record"]["order_known"],
        sorted((row["revision"], row["because"]) for row in held["grounds"].values()),
        {note["task_id"]: note["because"] for note in held["reconsiderations"].values() and [
            {"task_id": name, "because": engine.explain(name)["being_reconsidered"][0]["because"]} for name in ("task-a", "task-b")]},
        len(held["reconsiderations"]), len(held["deliveries"]), engine.feed(SOURCE)["position"],
    )


@pytest.mark.parametrize("stop", ["after-own-commit", "before-jethro-commit", "after-jethro-commit"])
def test_a_stop_at_any_moment_ends_where_an_undisturbed_run_does(both, tmp_path_factory, stop):
    mind, root = both
    calm = tmp_path_factory.mktemp("calm") / "copy"
    shutil.copytree(root, calm)
    assert _run(calm, "never").returncode == 0
    assert _run(root, stop).returncode == 9
    engine = mind.host(root)
    told = stop == "after-jethro-commit"
    assert (engine.look_up(FACT)["record"]["revision"] == "3") is told
    if not told:  # the gap can be seen before anything is repaired
        assert engine.unapplied(SOURCE, mind.current(mind.own_log(root)))["behind"] == [
            {"ref": FACT, "known": "1", "current": "3"}]
    for _ in range(2):  # recovering twice is the same as once
        mind.tell(mind.own_log(root), mind.host(root))
        ended = _seen(mind.host(root))
        assert ended[:-1] == _seen(mind.host(calm))[:-1]
        assert ended[-1]["revision"] == mind.own_log(root).position(mind.MIND)["revision"]
    assert mind.host(root).store.verify()["matches"]
    assert ended[0] == "3" and len(ended[2]) == 2


def test_a_restored_mind_is_noticed_and_reconciled(both, tmp_path_factory):
    """Finding: a restored log that has grown past the old position looks like nothing happened, unless commits are compared."""
    mind, root = both
    copy = tmp_path_factory.mktemp("old") / "mind"
    shutil.copytree(root / "mind", copy)
    assert _run(root, "never").returncode == 0
    shutil.rmtree(root / "mind")
    shutil.copytree(copy, root / "mind")
    log = mind.own_log(root)
    for text in ("Another second reading.", "Another third.", "Another fourth."):
        mind.believe(log, "u-1", text)
    engine = mind.host(root)
    assert log.position(mind.MIND)["revision"] > engine.feed(SOURCE)["position"]["revision"]
    done = mind.tell(log, engine)
    assert done["behind"][0]["current"] == "4" and engine.look_up(FACT)["record"]["revision"] == "4"
    assert mind.tell(log, engine)["applied"] is False
