"""A workspace on the pinned Tirzah record log. Nothing here is simulated."""

from __future__ import annotations

import json
import multiprocessing
import os
import random
import signal
import time

import pytest

pytestmark = pytest.mark.integration

from conftest import Clock

from jethro import model
from jethro.engine import Engine
from jethro.errors import JethroError
from jethro.store import JsonStore, plain_copy
from jethro.tirzah_store import TirzahStore

P = "participant-ada"


def _engine(path) -> Engine:
    return Engine(TirzahStore(path), clock=Clock())


def _ready(engine, *names):
    if P not in engine.store.load()["participants"]:
        engine.add_participant(P, "Ada", "human")
    for name in names:
        engine.add_task(name, task_id=name)
        engine.set_pertinence(name, scope="*", status="pertinent", because="Needed.")
        engine.undertake(name, P, because="Accepted.")


def _log_lines(store) -> list[dict]:
    return [json.loads(line) for line in store.log.log_path.read_text(encoding="utf-8").splitlines()]


def _lifecycle(engine) -> None:
    """Every kind of record, including several participants, executions and a rebound process."""
    engine.add_participant(P, "Ada", "human")
    engine.add_participant("participant-mind", "Mind", "digital_mind")
    engine.add_intent("intent-ship", "Ship.", holder=P)
    engine.add_outcome("outcome-shipped", "Shipped.", intent_id="intent-ship")
    engine.add_circumstance("circumstance-release", "A release.")
    for name in ("task-a", "task-b", "task-c"):
        engine.add_task(name, task_id=name, basis="inferred" if name == "task-c" else "stated")
        engine.set_pertinence(name, scope="*", status="pertinent", because="Needed.")
    engine.relate("serves_intent", "task-a", "intent-ship", reason="It ships.")
    engine.relate("contributes_to_outcome", "task-a", "outcome-shipped", reason="It ships.")
    engine.relate("arises_from", "task-a", "circumstance-release", reason="Now.")
    engine.relate("depends_on", "task-b", "task-a", reason="B needs A.")
    engine.relate("enables", "task-b", "task-c", reason="C needs B.", blocking=True)
    engine.propose_for("task-a", P, because="Suggested.")
    engine.undertake("task-a", P, because="Accepted.")
    engine.undertake("task-a", "participant-mind", because="Accepted.")
    engine.begin("task-a", P, because="Started.")
    engine.begin("task-a", "participant-mind", because="Checking.", contribution="verification")
    engine.pause("task-a", P, because="Lunch.")
    engine.resume("task-a", P, because="Back.")
    steps = [{"id": "s1", "name": "one", "action": "One."}]
    first = {"content_sha256": "aa" * 32, "plan_id": "p", "plan_revision": 1, "process_name": "P", "steps": steps}
    engine.bind_process("task-a", first, mode="process", reason="P realises A.")
    binding = engine.rebind_process("task-a", {**first, "content_sha256": "bb" * 32, "plan_revision": 2},
                                    mode="step", steps=["one"], reason="Revised.")
    engine.record_process_run("task-a", {"terminal": "completed"}, because="Walked.", binding_id=binding["id"])
    for name in ("task-a", "task-b", "task-c"):
        engine.record_realisation(name, summary="Held.", because="Done.")
    engine.add_condition("task-a", effect="reopen", scope="intent-ship", when_kind="information", name="recall",
                         because="Recalls matter.", recurring=True)
    engine.apply_event(kind="information", name="recall", because="Recalled.", delivery_id="delivery-1")
    engine.reopen("task-a", because="Doubt.")
    engine.confirm("task-b", because="B holds regardless.")
    engine.succeed("task-a", "Next.", because="Another release.", successor_id="task-next")
    engine.define_recurrence("recur-note", "Write a note.", because="Each time.")
    engine.spawn_instance("recur-note", because="This time.", task_id="task-note")
    engine.relate("depends_on", "task-a", "task-c", reason="A loop.")
    engine.release("task-a", "participant-mind", because="Handed back.")
    engine.add_intent("intent-file", "File it.", holder=P)
    engine.undertake("task-b", P, because="Accepted.")
    first = engine.begin("task-b", P, because="Started.")
    engine.undertake("task-b", "participant-mind", because="Accepted.")
    second = engine.begin("task-b", "participant-mind", because="Together.", joins=first["id"])
    engine.finish("task-b", P, because="Done.")
    engine.rest_on("task-b", "abigail:belief:b-1@1", because="It assumes this.")
    engine.reference_changed("abigail:belief:b-1@2", because="Corrected.", evidence=["finding-1"], delivery_id="delivery-2")
    engine.rest_on("task-b", "abigail:belief:b-1@2", because="Read again.")
    engine.state_instance("jethro", "ws-1", because="So that others can name it.")
    engine.take_up("abigail:mind-1", [], after=None, through={"revision": 2})
    engine.record_realisation("task-b", summary="Refiled.", because="Good for the file.", intent="intent-file",
                              execution_ids=[first["id"], second["id"]], evidence=["finding-1"])


def test_the_whole_lifecycle_reads_back_the_same_from_both_stores(tmp_path, monkeypatch):
    def deterministic():
        count = [0]

        def new_id(prefix):
            count[0] += 1
            return f"{prefix}-{count[0]:06d}"

        return new_id

    held = []
    for store in (JsonStore(tmp_path / "w.json"), TirzahStore(tmp_path / "log")):
        make = deterministic()
        for module in ("engine", "propagation"):
            monkeypatch.setattr(f"jethro.{module}.new_id", make)
        engine = Engine(store, clock=Clock())
        _lifecycle(engine)
        held.append(engine.store.load())
    assert all(held[0][name] for name in held[0] if name != "archives")
    assert held[0] == held[1]
    fresh = Engine(TirzahStore(tmp_path / "log"))
    assert fresh.store.load() == held[1]
    assert fresh.store.verify()["matches"]
    for task_id in held[1]["tasks"]:
        assert fresh.navigate(task_id) == Engine(JsonStore(tmp_path / "w.json")).navigate(task_id)


def test_every_record_has_its_own_identity(tmp_path):
    """Finding: a task and its realisation shared one identity, and one replaced the other."""
    engine = _engine(tmp_path / "log")
    _lifecycle(engine)
    workspace, store = engine.store.load(), engine.store
    found = {row["entity_id"] for row in store.log.query_entities("jethro", limit=None).rows}
    wanted = {"workspace"} | {f"events:{event['id']}" for event in workspace["events"]}
    for collection, records in workspace.items():
        if isinstance(records, dict):
            wanted |= {f"{collection}:{record.get('id') or key}" for key, record in records.items()}
    assert found == wanted
    row = workspace["realisations"]["task-a"]
    assert store.record("tasks", "task-a")["statement"] == "task-a"
    assert store.record("realisations", row["id"])["task_id"] == "task-a"
    assert store.related("realisations", row["id"], "realisation_of")["items"] == [
        {"collection": "tasks", "id": "task-a", "direction": "out"},
    ]
    assert store.related("realisations", row["id"], "established_by")["items"][0]["id"] == row["evidence_id"]


def test_relationships_can_be_followed_in_tirzah_without_loading_a_workspace(tmp_path):
    engine = _engine(tmp_path / "log")
    _lifecycle(engine)
    store = engine.store
    people = store.related("tasks", "task-a", "undertaken_by")
    assert [item["id"] for item in people["items"]] == [P]  # the other undertaking was released
    assert store.related("tasks", "task-a", "proposed_for")["total"] == 0
    assert store.related("tasks", "task-a", "depends_on", direction="in")["items"][0]["id"] == "task-b"
    assert store.related("tasks", "task-a", "realised_by")["items"][0]["id"] == "bb" * 32
    page = store.task_history("task-a", limit=4, offset=2)
    assert page["events"] == engine.history("task-a", limit=4, offset=2)
    assert page["total"] == len(engine.history("task-a"))
    # A recommendation is not recorded as an accepted fact.
    engine.propose_for("task-b", P, because="Suggested.")
    classes = {
        row["predicate"]: row["epistemic_class"]
        for row in store.log.query_assertions("jethro", subject_id="tasks:task-b", limit=None).rows
    }
    assert (classes["proposed_for"], classes["depends_on"]) == ("proposed", "accepted")
    inferred = store.log.query_assertions("jethro", subject_id="tasks:task-c", predicate="record_state").rows[0]
    assert inferred["epistemic_class"] == "inferred"


def test_hundreds_of_cycles_grow_the_log_steadily(tmp_path):
    """Finding: the source limit was exceeded after about 31 cycles, because each event held the history before it."""
    engine = _engine(tmp_path / "log")
    _ready(engine, "task-a", "task-b")
    engine.relate("depends_on", "task-b", "task-a", reason="B needs A.")
    engine.record_realisation("task-b", summary="Held.", because="Done.")
    engine.record_realisation("task-a", summary="Held.", because="Done.")
    sizes, longest = [], []
    for block in range(6):
        for number in range(50):
            engine.reopen("task-a", because=f"Doubt {number}.")
            engine.record_realisation("task-a", summary=f"Held {number}.", because="Checked.")
        sizes.append(engine.store.log.log_path.stat().st_size)
        longest.append(max(map(len, engine.store.log.log_path.read_text().splitlines()[-100:])))
    growth = [after - before for before, after in zip(sizes, sizes[1:])]
    assert max(growth) < min(growth) * 1.02
    assert max(longest[1:]) < min(longest) * 1.02 and max(longest) < 16 * 1024
    fresh = _engine(tmp_path / "log")
    seen = fresh.realisation("task-a")
    assert len(seen["evidence_ids"]) == 301 and len(seen["history"]) == 601
    assert len(fresh.store.revisions("realisations", seen["id"], limit=None)) == 601
    assert len(fresh.store.revisions("realisations", seen["id"], limit=10, offset=595)) == 6


def test_each_earlier_workspace_can_be_read_back(tmp_path):
    store = TirzahStore(tmp_path / "log")
    kept = {0: store.load()}

    class Recording(Engine):
        def _save(self, workspace):
            super()._save(workspace)
            if self._pending is None:
                kept[workspace["revision"]] = plain_copy(workspace)

    engine = Recording(store, clock=Clock())
    _lifecycle(engine)
    workspace = store.load()  # an edited copy that also removes a record
    del workspace["circumstances"]["circumstance-release"]
    store.save(workspace)
    kept[store.load()["revision"]] = store.load()
    assert len(kept) > 25
    for revision, expected in kept.items():
        assert store.load_at(revision) == expected
    with pytest.raises(JethroError) as raised:
        store.load_at(9999)
    assert raised.value.code == "store.revision"


def test_recorded_history_cannot_be_edited_or_removed(tmp_path):
    engine = _engine(tmp_path / "log")
    _lifecycle(engine)
    before = engine.store.load()

    def edited(change):
        workspace = engine.store.load()
        change(workspace)
        return workspace

    result = next(iter(before["results"]))
    for change in (
        lambda w: w["events"].pop(),
        lambda w: w["events"][0].update(reason="Rewritten."),
        lambda w: w["results"].pop(result),
        lambda w: w["results"][result].update(summary="Rewritten."),
    ):
        with pytest.raises(JethroError) as raised:
            engine.store.save(edited(change))
        assert raised.value.code in {"history.append_only", "tirzah.divergence"}
        assert engine.store.load() == before
    assert TirzahStore(tmp_path / "log").load() == before


def test_the_index_can_be_deleted_and_the_log_copied_alone(tmp_path):
    engine = _engine(tmp_path / "log")
    _lifecycle(engine)
    before = engine.store.load()
    engine.store.close()
    for path in (tmp_path / "log").iterdir():
        if path.name != "records.jsonl":
            path.unlink()
    assert TirzahStore(tmp_path / "log").load() == before
    (tmp_path / "copy").mkdir()
    (tmp_path / "copy" / "records.jsonl").write_bytes((tmp_path / "log" / "records.jsonl").read_bytes())
    copied = TirzahStore(tmp_path / "copy")
    assert copied.load() == before
    assert copied.verify()["matches"]


@pytest.mark.parametrize("point", ["before the log", "part way", "after the log", "in the index"])
def test_a_failure_at_any_point_leaves_one_whole_state(tmp_path, monkeypatch, point):
    import sqlite3

    import tirzah.record_log as record_log

    engine = _engine(tmp_path / "log")
    _ready(engine, "task-a")
    before = engine.store.load()
    log = engine.store.log
    if point == "in the index":
        real = log._ledger.add_assertion

        def fail(instance, assertion_id, **fields):
            if fields["predicate"] == "established_by":
                raise sqlite3.OperationalError("disk I/O error")
            real(instance, assertion_id, **fields)

        monkeypatch.setattr(log._ledger, "add_assertion", fail)
    else:
        real_append = record_log._append

        def fail(path, text):
            if point == "part way":
                with path.open("a") as handle:
                    handle.write(text[: len(text) // 2])
            if point == "after the log":
                real_append(path, text)
            raise OSError("stopped")

        monkeypatch.setattr(record_log, "_append", fail)
    if point == "after the log":
        engine.record_realisation("task-a", summary="Held.", because="Done.")  # published, so it stands
    else:
        with pytest.raises((OSError, sqlite3.OperationalError)):
            engine.record_realisation("task-a", summary="Held.", because="Done.")
    monkeypatch.undo()
    fresh = TirzahStore(tmp_path / "log")
    assert fresh.load() == engine.store.load()
    assert (fresh.load() == before) is (point != "after the log")
    assert fresh.verify()["matches"]
    engine.record_realisation("task-a", summary="Held again.", because="Done.")
    assert engine.realisation("task-a")["status"] == "realised"
    assert TirzahStore(tmp_path / "log").load() == engine.store.load()


def _add_until_killed(path: str, name: str) -> None:
    engine = Engine(TirzahStore(path))
    number = 0
    while True:
        try:
            with engine.batch():
                engine.add_task("Work.", task_id=f"task-{name}-{number}")
                engine.propose_for(f"task-{name}-{number}", P, because="Suggested.")
            number += 1
        except JethroError as exc:
            if exc.code != "store.conflict":
                raise


def test_killed_writers_leave_no_task_without_its_relationship(tmp_path):
    path = tmp_path / "log"
    engine = _engine(path)
    _ready(engine, "task-a")
    context = multiprocessing.get_context("fork")
    for attempt in range(6):
        writers = [context.Process(target=_add_until_killed, args=(str(path), f"{attempt}{side}")) for side in "xy"]
        for writer in writers:
            writer.start()
        time.sleep(0.15 + attempt * 0.017)
        for writer in writers:
            os.kill(writer.pid, signal.SIGKILL)
            writer.join()
        engine.add_task("Mark.", task_id=f"task-mark-{attempt}")
    workspace = engine.store.load()
    added = {name for name in workspace["tasks"] if name[5].isdigit()}
    proposed = {row["source"] for row in workspace["relationships"].values() if row["kind"] == "proposed_for"}
    assert added and added == proposed
    assert {f"task-mark-{attempt}" for attempt in range(6)} <= set(workspace["tasks"])
    assert engine.store.verify()["matches"]


def _add_some(path: str, name: str) -> None:
    engine = Engine(TirzahStore(path))
    for number in range(25):
        while True:
            try:
                engine.add_task("Work.", task_id=f"task-{name}-{number}")
                break
            except JethroError as exc:
                if exc.code != "store.conflict":
                    raise


def test_concurrent_writers_lose_no_update(tmp_path):
    TirzahStore(tmp_path / "log")
    context = multiprocessing.get_context("fork")
    writers = [context.Process(target=_add_some, args=(str(tmp_path / "log"), name)) for name in "abc"]
    for writer in writers:
        writer.start()
    for writer in writers:
        writer.join()
    assert [writer.exitcode for writer in writers] == [0, 0, 0]
    workspace = TirzahStore(tmp_path / "log").load()
    assert len(workspace["tasks"]) == workspace["revision"] == len(workspace["events"]) == 75


def test_a_stale_save_is_a_conflict(tmp_path):
    first, second = _engine(tmp_path / "log"), _engine(tmp_path / "log")
    _ready(first, "task-a")
    stale = second.store.load()
    first.revise_statement("task-a", "Changed.", reason="Clearer.")
    stale["tasks"]["task-a"]["statement"] = "Late."
    with pytest.raises(JethroError) as raised:
        second.store.save(stale)
    assert raised.value.code == "store.conflict"
    assert second.get_task("task-a")["statement"] == "Changed."
    assert [row["record"]["statement"] for row in second.store.revisions("tasks", "task-a")] == ["task-a", "Changed."]


def test_no_size_cap_applies_to_a_record_or_a_workspace(tmp_path):
    """Finding: a record over 64 KiB, and a workspace over 1 MiB, could not be stored."""
    store = TirzahStore(tmp_path / "log")
    engine = Engine(store)
    with engine.batch():
        engine.add_task("x" * (70 * 1024), task_id="task-large")
        for number in range(80):
            engine.add_task("n" * (16 * 1024), task_id=f"task-{number}")
    loaded = TirzahStore(tmp_path / "log").load()
    assert len(loaded["tasks"]) == 81
    assert len(loaded["tasks"]["task-large"]["statement"]) == 70 * 1024


def test_random_operations_keep_the_log_the_index_and_memory_in_step(tmp_path):
    chance = random.Random(3)
    engine = _engine(tmp_path / "log")
    names = [f"task-{number}" for number in range(12)]
    _ready(engine, *names)
    operations = [
        lambda a, b: engine.relate("depends_on", a, b, reason="r"),
        lambda a, b: engine.relate("enables", a, b, reason="r", blocking=chance.random() < 0.7),
        lambda a, b: engine.record_realisation(a, summary="s", because="r"),
        lambda a, b: engine.reopen(a, because=chance.choice(["x", "y"])),
        lambda a, b: engine.reconsider(a, because="r", participant=P),
        lambda a, b: engine.confirm(a, because="r"),
        lambda a, b: engine.undertake(a, P, because="r"),
        lambda a, b: engine.release(a, P, because="r"),
        lambda a, b: engine.supersede(a, because="r") if chance.random() < 0.1 else None,
        lambda a, b: engine.retire_relationship(chance.choice(list(engine.store.load()["relationships"])), reason="r"),
    ]
    refused = 0
    for _ in range(400):
        before = engine.store.load()
        try:
            chance.choice(operations)(*chance.sample(names, 2))
        except JethroError:
            refused += 1
            assert engine.store.load() == before
    assert 0 < refused < 300
    fresh = _engine(tmp_path / "log")
    assert fresh.store.load() == engine.store.load()
    assert fresh.store.verify()["matches"]
    active = {
        (row["source"], row["kind"], row["target"])
        for row in fresh.store.load()["relationships"].values() if row["status"] == "active"
    }
    for source, kind, target in active:
        ids = {item["id"] for item in fresh.store.related("tasks", source, kind, limit=None)["items"]}
        assert ids == {row[2] for row in active if row[:2] == (source, kind)}
    open_per_task = [
        (row["origin_task_id"], row["scope"], row["task_id"])
        for row in fresh.store.load()["reconsiderations"].values() if row["status"] == "pertinent"
    ]
    assert len(open_per_task) == len(set(open_per_task))


def test_a_file_is_not_opened_as_an_empty_workspace(tmp_path):
    path = tmp_path / "semantic.json"
    path.write_text("{}")
    with pytest.raises(JethroError) as raised:
        TirzahStore(path)
    assert raised.value.code == "tirzah.snapshot"
    assert model.SCHEMA == "jethro.workspace.v5"


def test_tirzah_follows_reliance_exactly_as_jethro_does(tmp_path):
    """One predicate for every kind of reliance, kept in step as relationships come and go."""
    from jethro.projection import reliance_network

    chance = random.Random(11)
    engine = _engine(tmp_path / "log")
    names = [f"task-{number}" for number in range(25)]
    _ready(engine, *names)
    for number in range(4):
        for name in chance.sample(names, 3):
            engine.rest_on(name, f"scl:requirement:r-{number}", because="It says so.")
    for _ in range(60):
        one, other = chance.sample(names, 2)
        kind = chance.choice(["depends_on", "enables", "part_of"])
        detail = {"reliance": "order_only"} if kind == "depends_on" and chance.random() < 0.3 else None
        engine.relate(kind, one, other, reason="r", detail=detail,
                      blocking=chance.random() < 0.7 if kind == "enables" else None)
        if chance.random() < 0.3:
            rows = [row for row in engine.store.load()["relationships"].values() if row["status"] == "active"
                    and row["kind"] != "undertaken_by"]
            engine.retire_relationship(chance.choice(rows)["id"], reason="No longer.")
    workspace = engine.store.load()
    for collection in ("tasks", "references"):
        for name in workspace[collection]:
            wanted = {step["task_id"]: (step["depth"], set(step["reached_from"]))
                      for step in reliance_network(workspace, name)[1:]}
            found = engine.store.affected(collection, name)
            assert found["complete"]
            assert {item["task_id"]: (item["depth"], set(item["reached_from"])) for item in found["items"]} == wanted


def test_another_writers_changes_are_taken_up_without_reading_everything(tmp_path, monkeypatch):
    first, second = _engine(tmp_path / "log"), _engine(tmp_path / "log")
    _ready(first, "task-a")
    assert second.store.load() == first.store.load()
    monkeypatch.setattr(TirzahStore, "_read", lambda *a, **k: pytest.fail("the whole workspace was read again"))
    _lifecycle_rest = [
        lambda: first.record_realisation("task-a", summary="Held.", because="Done."),
        lambda: first.rest_on("task-a", "abigail:belief:b@1", because="Assumed."),
        lambda: first.reference_changed("abigail:belief:b@2", because="Corrected."),
        lambda: first.add_intent("intent-x", "X.", holder=P),
        lambda: first.record_realisation("task-a", summary="For X.", because="Enough.", intent="intent-x"),
    ]
    for step in _lifecycle_rest:
        step()
        assert second.store.load() == first.store.load()
        second.revise_statement("task-a", f"By the other, {step}.", reason="Clearer.")
        assert first.store.load() == second.store.load()
    # An unsaved change is dropped, not mixed with what the other writer did.
    second.store.borrow()["tasks"]["task-a"]["statement"] = "Unsaved."
    first.add_task("Another.", task_id="task-b")
    assert second.store.load() == first.store.load()
    # A record removed through an edited copy is removed for the other reader too.
    edited = first.store.load()
    del edited["pertinences"][next(iter(edited["pertinences"]))]
    first.store.save(edited)
    assert second.store.load() == first.store.load()


def test_a_refused_save_does_not_mix_two_writers(tmp_path):
    first, second = _engine(tmp_path / "log"), _engine(tmp_path / "log")
    _ready(first, "task-a")
    with pytest.raises(JethroError) as raised, second.batch():
        second.revise_statement("task-a", "Second.", reason="r")
        first.revise_statement("task-a", "First.", reason="r")
    assert raised.value.code == "store.conflict"
    assert second.store.load() == first.store.load()
    assert second.get_task("task-a")["statement"] == "First."


def _take_part(path: str, name: str) -> None:
    engine = Engine(TirzahStore(path))
    for attempt in (
        lambda: engine.undertake("task-a", name, because="Mine too."),
        lambda: engine.begin("task-a", name, because=f"Started by {name}."),
        lambda: engine.finish("task-a", name, because=f"Finished by {name}."),
        lambda: engine.record_result("task-a", summary=f"From {name}.", because="Done.", reported_by=name),
        lambda: engine.reconsider("task-a", because="Doubt.", evidence=[f"finding-{name}"]),
    ):
        while True:
            try:
                attempt()
                break
            except JethroError as exc:
                if exc.code != "store.conflict":
                    raise


def test_participants_in_separate_processes_keep_their_own_history(tmp_path):
    engine = _engine(tmp_path / "log")
    names = [f"participant-{number}" for number in range(5)]
    engine.add_task("Together.", task_id="task-a")
    for name in names:
        engine.add_participant(name, name, "human")
    engine.record_realisation("task-a", summary="First.", because="Done.")
    context = multiprocessing.get_context("fork")
    workers = [context.Process(target=_take_part, args=(str(tmp_path / "log"), name)) for name in names]
    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join()
    assert [worker.exitcode for worker in workers] == [0] * 5
    card = engine.navigate("task-a")
    assert {row["participant_id"]: (row["status"], row["because"]) for row in card["executions"]} == {
        name: ("finished", f"Finished by {name}.") for name in names
    }
    assert {row["reported_by"] for row in card["evidence"]} == {None, *names}
    assert len(card["reconsiderations"]) == 1
    assert set(card["reconsiderations"][0]["evidence"]) == {f"finding-{name}" for name in names}
    assert engine.store.verify()["matches"]
