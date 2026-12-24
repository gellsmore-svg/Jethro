"""Standalone scale. Thousands of tasks must not hit an invented workspace cap."""

from __future__ import annotations

import time

from jethro.engine import Engine
from jethro.store import JsonStore


def test_two_thousand_tasks_project_and_round_trip(tmp_path):
    path = tmp_path / "workspace.json"
    engine = Engine(JsonStore(path), clock=lambda: "2026-12-24T00:00:00+00:00")
    engine.add_participant("participant-ada", "Ada", "human")
    engine.add_intent("intent-work", "Keep the work moving.", holder="participant-ada")
    started = time.perf_counter()
    for index in range(2000):
        task_id = f"task-{index:04d}"
        engine.add_task(f"Task {index}.", task_id=task_id, basis="stated", origin="Generated.")
        engine.set_pertinence(task_id, scope="*", status="pertinent", because="In scope.", basis="stated")
        if index > 0 and index % 2 == 0:
            engine.relate(
                "depends_on", task_id, f"task-{index - 1:04d}",
                reason="This one waits on the previous task.",
            )
    write_seconds = time.perf_counter() - started
    reloaded = Engine(JsonStore(path), clock=lambda: "2026-12-24T00:00:01+00:00")
    started = time.perf_counter()
    page = reloaded.project("pertinent", limit=50)
    attention = reloaded.project("waiting", limit=20)
    read_seconds = time.perf_counter() - started
    assert len(reloaded.store.load()["tasks"]) == 2000
    assert len(page["items"]) == 50
    assert attention["items"]
    assert write_seconds < 60, write_seconds
    assert read_seconds < 15, read_seconds
    size = path.stat().st_size
    assert size > 100_000
    # One more task appends its own change. It does not rewrite another copy.
    before = size
    reloaded.add_task("One more.", task_id="task-extra", basis="stated", origin="Incremental.")
    growth = path.stat().st_size - before
    assert growth > 0
    assert growth < 20_000, growth
