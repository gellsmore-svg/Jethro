"""A change anywhere in the suite can make a task pertinent to look at again. Jethro does not judge the change."""

from __future__ import annotations

import json

import pytest

from jethro import JethroError, Ref
from jethro.refs import read_ref, reference_id

BELIEF = "abigail/belief/agenda:cbo:17"


@pytest.fixture
def held(engine):
    engine.add_intent("intent-ship", "Ship it.")
    engine.add_intent("intent-archive", "Keep a record.")
    for name in ("task-a", "task-b", "task-c", "task-open"):
        engine.add_task(name, task_id=name)
        engine.set_pertinence(name, scope="*", status="pertinent", because="Needed.")
        if name != "task-open":
            engine.record_realisation(name, summary="Held.", because="Done.")
    engine.relate("depends_on", "task-b", "task-a", reason="B uses A.")
    engine.rest_on("task-a", f"{BELIEF}@1", because="It assumes the reader knows this.", label="Readers know it.")
    engine.rest_on("task-open", f"{BELIEF}@1", because="It assumes the same.")
    engine.rest_on("task-c", f"{BELIEF}@1", because="It mentions it.", kind="about")
    return engine


@pytest.mark.parametrize("ref", [
    Ref("abigail", "belief", "agenda:cbo:17"), Ref("scl", "requirement", "requirement-x", "9a0e3a27", "jethro"),
    Ref("ed", "witness", "50% @ page 3", "2"), Ref("deborah", "definition", "ab" * 32),
])
def test_a_reference_survives_text_and_json(ref):
    assert Ref.of(str(ref)) == ref
    assert read_ref(str(ref)) == read_ref(ref.to_dict()) == read_ref(ref) == ref
    assert reference_id(ref) == reference_id(ref.at("other"))


@pytest.mark.parametrize("earlier, shared", [
    ("abigail:memory:mind-3f9a21c4/u-1@2", "abigail:mind-3f9a21c4/memory/u-1@2"),
    ("mahalath:meaning:mind-3f9a21c4/abide@1", "mahalath:mind-3f9a21c4/meaning/abide@1"),
    ("scl:requirement:jethro::requirement-x", "scl:jethro/requirement/requirement-x"),
    ("abigail:memory:u-1@2", "abigail/memory/u-1@2"),
    ("ed:passage:mind-3f/x", "ed/passage/mind-3f/x"),
])
def test_an_earlier_reference_names_the_same_thing_as_the_shared_one(engine, earlier, shared):
    assert str(read_ref(earlier)) == str(read_ref(shared))
    engine.add_task("A.", task_id="task-a")
    engine.rest_on("task-a", earlier, because="It relies on it.")
    assert engine.look_up(shared)["held"]
    before = engine.store.load()
    engine.rest_on("task-a", shared, because="The same, written anew.")
    assert engine.store.load() == before


@pytest.mark.parametrize("bad", ["", "abigail:belief", "Abigail:belief:x", "a:b: ", {"owner": "a"}, 7, "a:b:x@",
                                 "abigail/belief", "Abigail/belief/x", "a/b/x@", {"authority": "a"},
                                 {"owner": "a", "kind": "b", "identifier": "x", "extra": 1}])
def test_a_malformed_reference_is_refused(bad):
    with pytest.raises(JethroError) as raised:
        read_ref(bad)
    assert raised.value.code == "reference.shape"


def test_a_changed_understanding_reaches_the_work_that_rests_on_it(held):
    found = held.reference_changed(f"{BELIEF}@2", because="Most readers do not know it.", evidence=["ed/survey/s-4@1"])
    assert {note["task_id"] for note in found["reconsiderations"]} == {"task-a", "task-b"}
    # Nothing was concluded for the open task, but the reason for doing it may have changed.
    assert found["not_realised"] == ["task-open"]
    seen = held.explain("task-b")["being_reconsidered"][0]
    reference_id = held.navigate("task-a")["references"][0]["reference_id"]
    assert seen["path"] == [reference_id, "task-a", "task-b"]
    assert seen["evidence"] == ["ed/survey/s-4@1"] and seen["origin"] == f"{BELIEF}@2"
    text = held.project("reconsideration")["items"][1]["reasons"][0]["text"]
    assert f"relies on {BELIEF}@2, which changed: Most readers do not know it." in text
    rests = held.explain("task-a")["rests_on"][0]
    assert (rests["ref"], rests["revision"], rests["changed_since"]) == (f"{BELIEF}@1", "1", "2")
    assert rests["label"] == "Readers know it."
    assert held.realisation("task-c")["status"] == "realised"
    # Read against the new understanding, it still holds.
    held.confirm("task-a", because="It explains the term anyway.")
    held.rest_on("task-a", f"{BELIEF}@2", because="Read again.")
    assert held.realisation("task-b")["status"] == "realised"
    assert held.explain("task-a")["rests_on"][0]["changed_since"] is None


def test_the_same_change_arrives_once_and_further_evidence_joins(held):
    first = held.reference_changed(f"{BELIEF}@2", because="Corrected.", evidence=["e-1"], delivery_id="abigail-41")
    before = held.store.load()
    assert first["what"] == "asked"
    for delivery in ({"delivery_id": "abigail-41"}, {}):
        again = held.reference_changed(f"{BELIEF}@2", because="Corrected.", evidence=["e-1"], **delivery)
        assert again == {**first, "what": "repeated"}
    assert held.store.load() == before
    again = held.reference_changed(f"{BELIEF}@3", because="Corrected.", evidence=["e-2"])
    assert [note["evidence"] for note in again["reconsiderations"]] == [["e-1", "e-2"]] * 2
    assert len(held.store.load()["reconsiderations"]) == 2


def test_a_change_can_matter_to_one_intent_only(held):
    held.reference_changed(f"{BELIEF}@2", because="Not true of customers.", intent="intent-ship")
    assert held.realisation("task-b", intent="intent-ship")["status"] == "under_reconsideration"
    assert held.realisation("task-b", intent="intent-archive")["status"] == "uncertain"
    held.confirm("task-a", because="Customers are told.", intent="intent-ship")
    assert held.realisation("task-a", intent="intent-ship")["status"] == "realised"
    # B no longer needs a look. Whether its general result suffices for shipping was never said.
    assert held.realisation("task-b", intent="intent-ship")["status"] == "uncertain"


def test_what_no_task_refers_to_touches_nothing(held):
    before = held.store.load()
    found = held.reference_changed("abigail/belief/unknown@2", because="Corrected.")
    assert found == {"reference": "abigail/belief/unknown@2", "known": False, "what": "unknown", "current": None,
                     "may_be": [], "reconsiderations": [], "not_realised": []}
    assert held.store.load() == before


def test_repeating_a_link_changes_nothing_and_a_retired_link_carries_nothing(held):
    before = held.store.load()
    held.rest_on("task-a", f"{BELIEF}@1", because="Said again.")
    assert held.store.load() == before
    link = next(row for row in held.traverse("task-a", kind="rests_on"))
    held.retire_relationship(link["id"], reason="It no longer uses it.")
    assert held.reference_changed(f"{BELIEF}@2", because="Corrected.")["reconsiderations"] == []


@pytest.mark.integration
def test_a_changed_requirement_reaches_tasks_through_scl_and_a_changed_belief_through_tirzah(held, tmp_path):
    """Each supplier finds what its own change affects. Jethro takes it from there."""
    import subprocess
    import sys

    from conftest import ROOT

    # SCL: which records does a changed requirement affect? Its own impact analysis says.
    code = """
import json, sys
from types import SimpleNamespace
from scl.foundations import analyse_impact
nodes = [{"id": "requirement-a", "type": "Requirement"}, {"id": "requirement-b", "type": "Requirement"},
         {"id": "requirement-c", "type": "Requirement"}]
links = [{"id": "l1", "type": "depends_on", "from": "requirement-b", "to": "requirement-a"}]
loaded = SimpleNamespace(nodes=nodes, relationships=links, by_id={n["id"]: n for n in nodes}, sources=[])
print(json.dumps(analyse_impact(loaded, "requirement-a", "contract")["affected"]))
"""
    run = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                         env={"PYTHONPATH": str(ROOT / ".deps/scl/src/tooling")})
    assert run.returncode == 0, run.stderr
    affected = json.loads(run.stdout)
    assert affected == ["requirement-b"]
    held.rest_on("task-c", "scl:product/requirement/requirement-b", because="It implements it.")
    touched = [
        note["task_id"] for name in affected
        for note in held.reference_changed(
            f"scl:product/requirement/{name}", because="requirement-a changed.")["reconsiderations"]
    ]
    assert touched == ["task-c"]

    # Tirzah: a consumer's belief gains a successor. The ledger says what changed and what rests on it.
    from tirzah.record_log import RecordLog

    by = {"authority": "abigail", "provenance": {"source": "test"}}
    log = RecordLog.open(tmp_path / "mind")
    log.create_instance("mind", config={"consumer": "test"}, authority="abigail")
    for name in ("reading", "agenda:cbo:17"):
        log.put_entity("mind", name, "belief", {}, **by)
    log.add_assertion("mind", "says@1", subject_id="reading", predicate="says", literal="yes",
                      epistemic_class="inferred", **by)
    log.add_assertion("mind", "g1", subject_id="agenda:cbo:17", predicate="grounded_on", object_id="reading",
                      epistemic_class="inferred", **by)
    seen = log.instance_revision("mind")
    log.supersede("mind", "says@1", replacement_id="says@2", literal="no", epistemic_class="inferred", **by)
    changed = {row["subject_id"] for row in log.changes("mind", seen)["assertions"] if row["supersedes"]}
    reached = [item["entity_id"] for item in log.reach("mind", changed, [("grounded_on", "in")])["items"]]
    touched = {
        note["task_id"] for name in reached
        for note in held.reference_changed(f"abigail/belief/{name}", because="A reading changed.",
                                           delivery_id=f"mind-{seen + 1}-{name.replace(':', '-')}")["reconsiderations"]
    }
    assert touched == {"task-a", "task-b"}
