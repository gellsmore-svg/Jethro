"""Round-trip through Tirzah's experimental consumer. The local store stays the default."""

from __future__ import annotations

import pytest

pytestmark = pytest.mark.integration

from jethro.engine import Engine
from jethro.errors import JethroError
from jethro.tirzah_store import TirzahStore


def _task(task_id: str, statement: str) -> dict:
    return {
        "id": task_id,
        "statement": statement,
        "basis": "stated",
        "origin": {"note": "", "source": ""},
        "created_at": "2026-12-24T00:00:00+00:00",
        "updated_at": "2026-12-24T00:00:00+00:00",
    }


def test_round_trip_projects_items_and_leaves_jobs_unused(tmp_path):
    from tirzah.experimental.consumer import API_VERSION

    assert API_VERSION == 1
    path = tmp_path / "semantic.json"
    store = TirzahStore(path)
    engine = Engine(store, clock=lambda: "2026-12-24T00:00:00+00:00")
    engine.add_participant("participant-ada", "Ada", "human")
    engine.add_task("Keep this task.", task_id="task-kept", basis="stated", origin="Recorded for the semantic store.")
    engine.undertake("task-kept", "participant-ada", because="Ada undertakes it.")
    engine.revise_statement("task-kept", "Keep this task, revised.", reason="The wording changed. The identity did not.")

    reopened = TirzahStore(path)
    again = Engine(reopened, clock=lambda: "2026-12-24T00:00:01+00:00")
    assert again.get_task("task-kept")["statement"] == "Keep this task, revised."
    assert again.project("undertaken", participant="participant-ada")["items"][0]["task_id"] == "task-kept"
    view = reopened.engine.active("jethro-reader", "jethro")
    assert view["status"] == "complete"
    kinds = {record["ref"][0] for record in view["records"] if record.get("ref")}
    assert "work" not in kinds
    relations = {
        record["relation"]
        for record in view["records"]
        if record.get("ref") and record["ref"][0] == "assertion" and record.get("status") == "active"
    }
    assert "undertaken_by" in relations
    assert "described_by" in relations


def test_many_tasks_are_addressable_records(tmp_path):
    store = TirzahStore(tmp_path / "semantic.json")
    workspace = store.load()
    for index in range(40):
        workspace["tasks"][f"task-{index}"] = _task(f"task-{index}", f"Task {index}.")
    store.save(workspace)
    loaded = TirzahStore(tmp_path / "semantic.json").load()
    assert len(loaded["tasks"]) == 40
    assert loaded["revision"] == 1
    assert loaded["tasks"]["task-7"]["statement"] == "Task 7."


def test_journal_size_limit(tmp_path):
    store = TirzahStore(tmp_path / "semantic.json")
    workspace = store.load()
    workspace["tasks"]["task-large"] = {
        "id": "task-large",
        "statement": "x" * (70 * 1024),
        "basis": "stated",
        "origin": {"note": "", "source": ""},
        "created_at": "2026-12-24T00:00:00+00:00",
        "updated_at": "2026-12-24T00:00:00+00:00",
    }
    with pytest.raises(JethroError) as raised:
        store.save(workspace)
    assert raised.value.code == "tirzah.bounds"
    assert store.load()["tasks"] == {}


def test_revision_history_and_a_stale_save_are_kept_apart(tmp_path):
    path = tmp_path / "semantic.json"
    store = TirzahStore(path)
    engine = Engine(store, clock=lambda: "2026-12-24T00:00:00+00:00")
    engine.add_task("First wording.", task_id="task-kept", basis="stated", origin="Recorded.")
    engine.revise_statement("task-kept", "Second wording.", reason="The wording changed.")
    texts = [
        item["record"]["statement"]
        for item in store.source_revisions("task-kept")
        if item.get("collection") == "tasks"
    ]
    assert texts[0] == "First wording."
    assert texts[-1] == "Second wording."
    stale = store.load()
    stale["revision"] = 0
    stale["tasks"]["task-other"] = _task("task-other", "This write is late.")
    with pytest.raises(JethroError) as raised:
        store.save(stale)
    assert raised.value.code == "store.conflict"
    assert "task-other" not in TirzahStore(path).load()["tasks"]


def test_a_population_can_pass_one_mebibyte_and_one_mapping(tmp_path):
    import tirzah.experimental.semantic_store as semantic_store

    assert semantic_store.MAX_STORE_BYTES > semantic_store.MAX_STATE_BYTES
    store = TirzahStore(tmp_path / "semantic.json")
    workspace = store.load()
    statement = "n" * (16 * 1024)
    for index in range(80):
        workspace["tasks"][f"task-{index}"] = _task(f"task-{index}", statement)
    store.save(workspace)
    loaded = TirzahStore(tmp_path / "semantic.json").load()
    assert len(loaded["tasks"]) == 80
    assert store.path.stat().st_size > semantic_store.MAX_STATE_BYTES
    assert store.path.stat().st_size <= semantic_store.MAX_STORE_BYTES
