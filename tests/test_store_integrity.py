"""The standalone store: nothing is lost quietly and nothing unsaved is published."""

from __future__ import annotations

import json
import os

import pytest

from jethro.engine import Engine
from jethro.errors import JethroError
from jethro.store import JsonStore


def _v2_workspace() -> dict:
    """A 0.2 workspace: the realisation holds its history, and events hold copies of it."""
    history = [
        {"status": "realised", "because": "Done.", "evidence_ids": ["result-1"], "at": "t1"},
        {"status": "under_reconsideration", "because": "Doubt.", "evidence_ids": ["result-1"], "at": "t2"},
        {"status": "realised", "because": "Done again.", "evidence_ids": ["result-1", "result-2"], "at": "t3"},
    ]
    row = {"task_id": "task-a", "status": "realised", "because": "Done again.",
           "evidence_ids": ["result-1", "result-2"], "history": history, "at": "t3"}
    return {
        "schema": "jethro.workspace.v2", "revision": 7,
        "tasks": {"task-a": {"id": "task-a", "statement": "A.", "basis": "stated",
                             "origin": {"note": "", "source": ""}, "created_at": "t0", "updated_at": "t0"}},
        "results": {key: {"id": key, "task_id": "task-a", "summary": key, "at": "t"} for key in ("result-1", "result-2")},
        "realisations": {"task-a": row},
        "executions": {"exec-1": {"id": "exec-1", "task_id": "task-a", "participant_id": "p", "status": "paused",
                                  "because": "x", "at": "t", "history": [{"status": "in_progress"}, {"status": "paused"}]}},
        "events": [{"id": "event-1", "at": "t3", "task_id": "task-a", "kind": "outcome_realised",
                    "reason": "Done again.", "before": None, "after": row}],
    }


@pytest.mark.parametrize("form", ["one line", "one line, no newline", "indented", "0.2 journal"])
def test_an_older_file_is_carried_whole_through_the_first_save(tmp_path, form):
    """Finding: the first save kept only the changed records, and a file with no final newline loaded as empty."""
    path = tmp_path / "w.json"
    old = _v2_workspace()
    if form == "0.2 journal":
        patch = {"revision": 7, "events_append": old["events"],
                 "upserts": {key: value for key, value in old.items() if isinstance(value, dict)}}
        path.write_text(json.dumps({"schema": "jethro.journal.v1"}) + "\n" + json.dumps(patch) + "\n")
    else:
        path.write_text(json.dumps(old, indent=1 if form == "indented" else None) + ("" if "no newline" in form else "\n"))
    original = path.read_bytes()
    engine = Engine(JsonStore(path))
    engine.add_task("B.", task_id="task-b")
    engine.reopen("task-a", because="More doubt.")

    again = Engine(JsonStore(path))
    workspace = again.store.load()
    assert set(workspace["tasks"]) == {"task-a", "task-b"}
    assert workspace["revision"] == 9
    assert workspace["events"][0] == old["events"][0]
    archives = {row["collection"]: row["record"] for row in workspace["archives"].values()}
    assert archives["realisations"] == old["realisations"]["task-a"]
    assert archives["executions"] == old["executions"]["exec-1"]
    seen = again.realisation("task-a")
    assert seen["id"] != "task-a"
    assert seen["evidence_ids"] == ["result-1", "result-2"]
    assert [entry["status"] for entry in seen["history"]] == [
        "realised", "under_reconsideration", "realised", "under_reconsideration",
    ]
    assert (tmp_path / "w.json.bak").read_bytes() == original


@pytest.mark.parametrize("content", [b"not json", b'{"schema": "other"}\n', b'{"tasks": {', b"[]\n"])
def test_an_unreadable_file_is_refused_and_left_alone(tmp_path, content):
    path = tmp_path / "w.json"
    path.write_bytes(content)
    with pytest.raises(ValueError):
        Engine(JsonStore(path)).add_task("B.")
    assert path.read_bytes() == content


def test_an_operation_that_fails_part_way_is_not_published_by_the_next_one(engine):
    engine.add_task("A.", task_id="task-a")
    before = engine.store.load()
    with pytest.raises(JethroError):
        engine.bind_process("task-missing", {"content_sha256": "ab" * 32, "steps": []}, mode="process", reason="r")
    live = engine.store.borrow()
    live["tasks"]["task-a"]["origin"]["note"] = "edited, then the operation failed"
    live["tasks"]["task-x"] = {"id": "task-x"}
    del live["tasks"]["task-a"]
    live["events"][0]["reason"] = "rewritten"
    live["events"].append({"id": "event-x"})
    assert engine.store.load() == before
    engine.add_task("B.", task_id="task-b")
    after = engine.store.load()
    assert set(after["tasks"]) == {"task-a", "task-b"}
    assert after["tasks"]["task-a"] == before["tasks"]["task-a"]
    assert after["events"][:-1] == before["events"]


def test_a_save_that_cannot_be_written_leaves_neither_memory_nor_file_changed(tmp_path, monkeypatch):
    path = tmp_path / "w.json"
    engine = Engine(JsonStore(path))
    engine.add_task("A.", task_id="task-a")
    before, held = path.read_bytes(), engine.store.load()

    def full(_descriptor):
        raise OSError(28, "No space left on device")

    with monkeypatch.context() as patch:
        patch.setattr(os, "fsync", full)
        with pytest.raises(OSError):
            engine.add_task("Lost.", task_id="task-lost")
    assert path.read_bytes() == before
    assert engine.store.load() == held
    engine.add_task("B.", task_id="task-b")
    assert set(JsonStore(path).load()["tasks"]) == {"task-a", "task-b"}


def test_a_batch_is_one_revision_and_a_failed_batch_is_none(tmp_path):
    path = tmp_path / "w.json"
    engine = Engine(JsonStore(path))
    with engine.batch():
        engine.add_participant("participant-ada", "Ada", "human")
        engine.add_task("A.", task_id="task-a")
        engine.propose_for("task-a", "participant-ada", because="Suggested.")
        assert engine.project("proposed", participant="participant-ada")["items"]
    assert engine.store.load()["revision"] == 1
    with pytest.raises(JethroError), engine.batch():
        engine.add_task("B.", task_id="task-b")
        engine.add_task("A.", task_id="task-a")
    assert engine.store.load() == JsonStore(path).load()
    assert set(engine.store.load()["tasks"]) == {"task-a"}


def test_two_writers_conflict_rather_than_replace_each_other(tmp_path):
    first, second = Engine(JsonStore(tmp_path / "w.json")), Engine(JsonStore(tmp_path / "w.json"))
    first.add_task("A.", task_id="task-a")
    with pytest.raises(JethroError) as raised, second.batch():
        second.add_task("B.", task_id="task-b")
        first.add_task("C.", task_id="task-c")
    assert raised.value.code == "store.conflict"
    assert set(second.store.load()["tasks"]) == {"task-a", "task-c"}
    second.add_task("B.", task_id="task-b")
    assert set(first.store.load()["tasks"]) == {"task-a", "task-b", "task-c"}


def test_a_0_1_realisation_without_a_history_list_still_has_a_history(tmp_path):
    old = {
        "schema": "jethro.workspace.v1", "revision": 0, "events": [],
        "tasks": {"task-a": {"id": "task-a", "statement": "A.", "basis": "stated"}},
        "executions": {"task-a": {"participant_id": "p", "status": "begun", "because": "x", "at": "t"}},
        "realisations": {"task-a": {"task_id": "task-a", "status": "realised", "because": "Done.",
                                    "evidence_ids": ["result-1"], "at": "t1"}},
    }
    path = tmp_path / "w.json"
    path.write_text(json.dumps(old, indent=2) + "\n")
    engine = Engine(JsonStore(path))
    seen = engine.realisation("task-a")
    assert [(row["status"], row["because"]) for row in seen["history"]] == [("realised", "Done.")]
    assert seen["evidence_ids"] == ["result-1"]
    execution = engine.store.load()["executions"]["exec-task-a"]
    assert (execution["task_id"], execution["status"]) == ("task-a", "in_progress")
