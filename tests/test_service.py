"""Abigail's side of the contract, using only what crosses the boundary: JSON in, JSON out."""

from __future__ import annotations

import json
import re

import pytest

from conftest import Clock

from jethro import Caller, Engine, JsonStore, Ref, call
from jethro.contracts import READS
from jethro.service import OPERATIONS

ADA, MIND = "participant-ada", "participant-abigail"


class Boundary:
    """What Abigail holds: a function from JSON to JSON, bound by the host to its own identity."""

    def __init__(self, store):
        self._engine = Engine(store, clock=Clock(), caller=Caller(MIND, "the host runs this mind"))

    def __call__(self, operation, **arguments):
        sent = json.loads(json.dumps(arguments))
        got = json.loads(json.dumps(call(self._engine, operation, sent)))
        assert got["schema"] == "jethro.response.v1"
        return got

    def ok(self, operation, **arguments):
        got = self(operation, **arguments)
        assert got["ok"], got
        return got["result"]

    def refused(self, operation, **arguments):
        got = self(operation, **arguments)
        assert not got["ok"]
        return got["error"]["code"]


@pytest.fixture(params=["json", "tirzah"])
def store(request, tmp_path):
    if request.param == "json":
        return JsonStore(tmp_path / "w.json")
    pytest.importorskip("tirzah.record_log")
    from jethro.tirzah_store import TirzahStore

    return TirzahStore(tmp_path / "log")


def test_abigail_can_do_everything_it_needs(store):
    abigail = Boundary(store)
    ada = Engine(store, clock=Clock(), caller=Caller(ADA, "local login"))
    ada.add_participant(ADA, "Ada", "human")
    ada.add_intent("intent-publish", "Publish the paper.", holder=ADA)
    abigail.ok("add_participant", participant_id=MIND, name="Abigail", kind="digital_mind")

    # A question that it means to spend effort on becomes a task. The question stays with Abigail.
    question = "abigail/question/agenda:cbo:17@3"
    saved = abigail("batch", operations=[
        {"operation": "add_task", "arguments": {"statement": "Check the figures.", "task_id": "task-check", "basis": "inferred"}},
        {"operation": "rest_on", "arguments": {"task_id": "task-check", "reference": question, "kind": "arises_from",
                                               "because": "The question led to it."}},
        {"operation": "rest_on", "arguments": {"task_id": "task-check", "reference": "abigail/memory/claim-8@1",
                                               "because": "It takes this as given."}},
        {"operation": "relate", "arguments": {"kind": "serves_intent", "source": "task-check", "target": "intent-publish",
                                              "reason": "A paper needs sound figures."}},
        {"operation": "set_pertinence", "arguments": {
            "task_id": "task-check", "intent": "intent-publish", "status": "pertinent", "because": "The reply is due.",
            "basis": "inferred", "respects": {"substantiation": "One source only.", "discriminating_potential": "High."}}},
        {"operation": "undertake", "arguments": {"task_id": "task-check", "participant_id": MIND, "because": "Asked to."}},
    ])
    assert saved["ok"] and saved["revision"] == 4

    # Project a task for a person, and tell the suggestion from a commitment.
    abigail.ok("add_task", statement="Send the reply.", task_id="task-reply", basis="recommended")
    abigail.ok("relate", kind="depends_on", source="task-reply", target="task-check", reason="It reports the check.")
    abigail.ok("set_pertinence", task_id="task-reply", scope="*", status="pertinent", because="The reviewer waits.")
    abigail.ok("propose_for", task_id="task-reply", participant_id=ADA, because="Ada knows the reviewer.")
    assert abigail.refused("undertake", task_id="task-reply", participant_id=ADA, because="She should.") == "authority.caller"
    for_ada = abigail.ok("project", view="all", participant=ADA, intent="intent-publish")["items"]
    reply = next(item for item in for_ada if item["task_id"] == "task-reply")
    assert reply["distinctions"]["recommendation"] and not reply["distinctions"]["established_commitment"]
    assert {row["aspect"] for row in reply["aspects"]} == {"pertinent", "suggested", "blocked"}

    # What can it act on, and what is blocked?
    mine = {"participant": MIND, "intent": "intent-publish"}
    assert [row["task_id"] for row in abigail.ok("project", view="actionable", **mine)["items"]] == ["task-check"]
    assert [row["task_id"] for row in abigail.ok("project", view="blocked", **mine)["items"]] == ["task-reply"]

    # Work, evidence, a result, and the judgement that it suffices.
    work = abigail.ok("begin", task_id="task-check", participant_id=MIND, because="Started.")
    abigail.ok("finish", task_id="task-check", participant_id=MIND, because="Recomputed.")
    abigail.ok("record_realisation", task_id="task-check", summary="Sound.", because="Two methods agree.",
               intent="intent-publish", execution_ids=[work["id"]], evidence=["abigail/enquiry/e-5@2"])
    ada.undertake("task-reply", ADA, because="I will.")
    ada.record_realisation("task-reply", summary="Sent.", because="Sent.", intent="intent-publish")

    # It corrects a memory. The work that took it as given has to be looked at, for a stated reason.
    changed = {"reference": "abigail/memory/claim-8@2", "because": "The source was withdrawn.",
               "evidence": ["abigail/memory/note-31@1"], "delivery_id": "claim-8-revision-2"}
    touched = abigail.ok("reference_changed", **changed)
    assert [note["task_id"] for note in touched["reconsiderations"]] == ["task-check", "task-reply"]
    revision = store.load()["revision"]
    assert abigail.ok("reference_changed", **changed) == {**touched, "what": "repeated"} and store.load()["revision"] == revision
    why = abigail.ok("explain", task_id="task-reply", intent="intent-publish")
    assert why["being_reconsidered"][0]["because"] == "The source was withdrawn."
    assert why["being_reconsidered"][0]["origin"] == "abigail/memory/claim-8@2"
    assert why["being_reconsidered"][0]["path"][1:] == ["task-check", "task-reply"]
    abigail.ok("confirm", task_id="task-check", because="The second method did not use it.", intent="intent-publish")
    assert abigail.ok("realisation", task_id="task-reply", intent="intent-publish")["status"] == "realised"

    # History and navigation, by typed references that a navigator can follow to their owners.
    history = abigail.ok("history", task_id="task-check", limit=100)
    assert {event["by"]["participant_id"] for event in history} == {MIND}
    card = abigail.ok("navigate", task_id="task-check", **mine)
    links = {row["relationship"]: row["ref"] for row in card["references"]}
    assert links == {"arises_from": question, "rests_on": "abigail/memory/claim-8@1"}
    assert card["task"]["ref"] == "jethro/task/task-check"
    assert Ref.of(links["arises_from"]).identifier == "agenda:cbo:17"
    done = next(row for row in card["evidence"] if row["establishes_outcome"])
    assert done["reported_by"] == MIND and done["evidence"] == ["abigail/enquiry/e-5@2"]

    # Jethro holds the identifiers and nothing of what Abigail thinks.
    held = store.load()["references"].values()
    assert all(set(row) == {"id", "authority", "instance", "kind", "identifier", "revision", "label", "at",
                            "order_known", "could_be", "counted", "gone"} for row in held)


def test_refusals_are_answers_with_stable_codes(store):
    abigail = Boundary(store)
    assert abigail.refused("save") == "request.operation"
    assert abigail.refused("_load") == "request.operation"
    assert abigail.refused("add_task") == "request.arguments"
    assert abigail.refused("add_task", statement="x", caller=ADA) == "request.arguments"
    assert abigail.refused("add_task", statement=7) == "request.arguments"
    assert abigail.refused("add_task", statement="x", task_id="not an id") == "request.value"
    assert abigail.refused("navigate", task_id="task-none") == "task.missing"
    assert abigail.refused("batch", operations=[{"operation": "batch", "arguments": {"operations": []}}]) == "request.operation"
    before = store.load()
    assert abigail.refused("batch", operations=[
        {"operation": "add_task", "arguments": {"statement": "x", "task_id": "task-x"}},
        {"operation": "undertake", "arguments": {"task_id": "task-x", "participant_id": "nobody", "because": "x"}},
    ]) == "record.missing"
    assert store.load() == before


def test_a_reader_cannot_write_and_a_conflict_can_be_repeated(tmp_path):
    engine = Engine(JsonStore(tmp_path / "w.json"))
    for operation in sorted(OPERATIONS):
        got = call(engine, operation, {}, read_only=True)
        if operation in {"changes", "task_candidates"}:
            assert got["ok"]  # these need no arguments
            continue
        assert got["ok"] is False
        assert (got["error"]["code"] == "request.read_only") is (operation not in READS)
    other = Engine(JsonStore(tmp_path / "w.json"))
    real = engine.add_task

    def raced(**arguments):
        workspace = engine._load()
        other.add_task("First.", task_id="task-first")
        engine._add_task_in(workspace, arguments["statement"], task_id="task-late", basis="stated", origin="")
        engine._save(workspace)

    engine.add_task = raced
    got = call(engine, "add_task", {"statement": "Late."})
    assert got["error"]["code"] == "store.conflict" and got["error"]["retryable"] is True
    engine.add_task = real
    assert call(engine, "add_task", {"statement": "Late.", "task_id": "task-late"})["ok"]
    assert set(other.store.load()["tasks"]) == {"task-first", "task-late"}


def test_portable_identifiers_from_abigails_agenda_fit():
    """Abigail exports ``portable_id`` for a task and keeps ``agenda:...`` as the question's own identity."""
    assert re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]{0,79}", "agenda-cbo-17")
    assert str(Ref("abigail", "question", "agenda:cbo:17", 3)) == "abigail/question/agenda:cbo:17@3"
