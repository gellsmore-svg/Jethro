"""Measure both stores on one generated workspace. Prints JSON. Nothing is estimated.

    PYTHONPATH=src:/path/to/pinned/Tirzah/src python benchmarks/run.py [--tasks 1000 3000] [--cycles 400]

The workspace is generated, not real use: each task has an assessment, a
recommendation, an intent and an undertaking, two in three depend on an
earlier task, and all are realised. Times are single runs on one machine.
"""

from __future__ import annotations

import argparse
import json
import platform
import random
import statistics
import tempfile
import time
from pathlib import Path

from jethro.engine import Engine
from jethro.store import JsonStore
from jethro.tirzah_store import TirzahStore

PEOPLE = [f"participant-{number}" for number in range(8)]
INTENTS = [f"intent-{number}" for number in range(20)]


def timed(action):
    started = time.perf_counter()
    result = action()
    return time.perf_counter() - started, result


def many(action, inputs) -> dict:
    """Milliseconds for one call, over several calls."""
    times = sorted(timed(lambda value=value: action(value))[0] * 1000 for value in inputs)
    return {"median_ms": round(statistics.median(times), 2), "max_ms": round(times[-1], 2), "calls": len(times)}


def size(path: Path, authoritative: bool = True) -> int:
    if path.is_file():
        return path.stat().st_size
    return (path / "records.jsonl").stat().st_size if authoritative else sum(
        part.stat().st_size for part in path.glob("index.sqlite*")
    )


def fill(engine: Engine, count: int) -> None:
    chance = random.Random(1)
    with engine.batch():
        for name in PEOPLE:
            engine.add_participant(name, name, "human")
        for name in INTENTS:
            engine.add_intent(name, name, holder=chance.choice(PEOPLE))
    for start in range(0, count, 100):
        with engine.batch():
            workspace = engine._load()
            for number in range(start, min(start + 100, count)):
                name = f"task-{number}"
                person = chance.choice(PEOPLE)
                engine.add_task(f"Do the piece of work numbered {number}.", task_id=name, origin="Generated.")
                engine._set_pertinence_in(
                    workspace, name, scope="*", context={"participant": None, "intent": None, "circumstances": []},
                    status="pertinent", because="It is in scope.", basis="stated",
                )
                for kind, target in (("serves_intent", chance.choice(INTENTS)), ("proposed_for", person),
                                     ("undertaken_by", person)):
                    engine._relationship(workspace, kind, name, target, "Generated.")
                if number and chance.random() < 2 / 3:
                    before = f"task-{max(0, number - chance.randint(1, 40))}"
                    if before != name:
                        engine._relationship(workspace, "depends_on", name, before, "It needs that outcome.")
                engine.record_realisation(name, summary="It held.", because="It was done.")


def measure(kind: str, count: int, directory: Path) -> dict:
    path = directory / f"{kind}-{count}"

    def opened():
        return Engine(TirzahStore(path) if kind == "tirzah" else JsonStore(path))

    engine = opened()
    seconds, _ = timed(lambda: fill(engine, count))
    workspace = engine.store.load()
    records = sum(len(value) for value in workspace.values() if isinstance(value, (dict, list)))
    chance = random.Random(2)
    names = [f"task-{chance.randrange(count)}" for _ in range(20)]
    found = {
        "store": kind, "tasks": count, "records": records,
        "relationships": len(workspace["relationships"]), "events": len(workspace["events"]),
        "bulk_write_s": round(seconds, 2),
        "authoritative_bytes": size(path), "bytes_per_task": round(size(path) / count),
        "single_write": many(lambda name: engine.revise_statement(name, "Revised.", reason="Clearer."), names),
        "open_and_load_s": round(timed(lambda: opened().store.load())[0], 3),
        "navigate": many(engine.navigate, names),
        "traverse": many(lambda name: engine.traverse(name, direction="both"), names),
        "participant_projection": many(lambda who: engine.project("attention", participant=who), PEOPLE[:3]),
        "whole_projection_first_page": many(lambda _: engine.project("all", limit=50), range(3)),
        "intent_projection": many(lambda what: engine.project("intent", intent=what), INTENTS[:3]),
    }
    # Another process writes one change. What does it cost a reader that already holds the workspace?
    other = opened()
    other.store.load()

    def refresh(name):
        other.revise_statement(name, "Revised elsewhere.", reason="Clearer.")
        return timed(engine.store.borrow)[0] * 1000

    times = sorted(refresh(name) for name in names)
    found["refresh_after_another_writer"] = {
        "median_ms": round(statistics.median(times), 2), "max_ms": round(times[-1], 2), "calls": len(times),
    }
    if kind == "tirzah":
        store = engine.store
        found["affected_from_index"] = many(lambda name: store.affected("tasks", name), names)
        found["index_bytes"] = size(path, authoritative=False)
        found["one_record_from_index"] = many(lambda name: store.record("tasks", name), names)
        found["one_task_history_from_index"] = many(store.task_history, names)
        found["traverse_from_index"] = many(
            lambda name: store.related("tasks", name, "depends_on", direction="both"), names,
        )
        found["verify_by_replay_s"] = round(timed(store.verify)[0], 2)
        found["index_rebuild_s"] = round(timed(store.log.rebuild)[0], 2)
        half = workspace["revision"] // 2
        found["read_an_earlier_workspace_s"] = round(timed(lambda: store.load_at(half))[0], 2)
    before = size(path)
    seconds, notices = timed(lambda: engine.reconsider("task-0", because="New evidence."))
    found["reconsideration"] = {
        "tasks_reached": len(notices), "s": round(seconds, 3), "bytes": size(path) - before,
        "confirm_and_withdraw_s": round(timed(lambda: engine.confirm("task-0", because="It holds."))[0], 3),
    }
    return found


def cycles(kind: str, count: int, directory: Path) -> dict:
    path = directory / f"{kind}-cycles"
    engine = Engine(TirzahStore(path) if kind == "tirzah" else JsonStore(path))
    engine.add_task("A task that comes back.", task_id="task-a")
    engine.record_realisation("task-a", summary="It held.", because="Done.")
    points = []
    for part in range(4):
        start, before = time.perf_counter(), size(path)
        for _ in range(count // 4):
            engine.reopen("task-a", because="New evidence arrived.")
            engine.record_realisation("task-a", summary="It held.", because="It was checked again.")
        spent = time.perf_counter() - start
        points.append({
            "cycles": (part + 1) * (count // 4),
            "bytes_per_cycle": round((size(path) - before) / (count // 4)),
            "ms_per_cycle": round(spent * 1000 / (count // 4), 2),
        })
    return {"store": kind, "quarters": points, "authoritative_bytes": size(path)}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--tasks", type=int, nargs="+", default=[1000, 3000])
    parser.add_argument("--cycles", type=int, default=400)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as directory:
        print(json.dumps({
            "python": platform.python_version(), "platform": platform.platform(),
            "workspaces": [measure(kind, count, Path(directory)) for count in args.tasks for kind in ("json", "tirzah")],
            "repeated_change": [cycles(kind, args.cycles, Path(directory)) for kind in ("json", "tirzah")],
        }, indent=1))


if __name__ == "__main__":
    main()
