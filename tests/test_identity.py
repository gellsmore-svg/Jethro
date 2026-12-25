"""The words are not the task. Whoever can tell says which task is meant, and doubt is kept."""

from __future__ import annotations

import pytest

from conftest import Clock

from jethro import Caller, Engine, JethroError, JsonStore

SHIP, KEEP = "intent-ship", "intent-archive"


@pytest.fixture
def work(engine):
    engine.add_participant("ada", "Ada", "human")
    engine.add_participant("mind", "Mind", "digital_mind")
    engine.add_intent(SHIP, "Ship it.")
    engine.add_intent(KEEP, "Keep a record.")
    engine.establish_task("Check the figures.", because="The paper needs it.", new_task_id="task-a", intent=SHIP,
                          arises_from="abigail:mind-1/question/q-1@1")
    return engine


def _code(call, *args, **kwargs):
    with pytest.raises(JethroError) as raised:
        call(*args, **kwargs)
    return raised.value.code


def test_the_same_words_for_another_end_are_not_taken_for_the_same_task(work):
    before = work.store.load()
    seen = work.establish_task("check the  figures.", because="The archive needs it.", intent=KEEP)
    assert seen["status"] == "undecided" and work.store.load() == before
    row = seen["candidates"][0]
    assert row["shares"] == [{"what": "wording"}]
    assert row["differs"] == [{"what": "intent", "asked": KEEP, "held": [SHIP]}]
    # Two different judgements are both possible.
    made = work.establish_task("Check the figures.", because="Those of another year.", identity="distinct", intent=KEEP)
    assert made["created"] and made["task_id"] != "task-a"
    same = work.establish_task("Check the figures.", because="It is the same check.", identity="extends",
                               task_id="task-a", intent=KEEP)
    assert (same["task_id"], same["created"]) == ("task-a", False)
    assert {row["scope"] for row in work.navigate("task-a")["pertinence"]} == {SHIP, KEEP}


def test_rewording_changes_no_identity_and_every_wording_can_be_read(work):
    work.revise_statement("task-a", "Check every figure twice.", reason="Once was too few.")
    assert work.revise_statement("task-a", "Check every figure twice.", reason="Again.")["revision"] == 2
    assert work.look_up("jethro/task/task-a@1")["record"]["statement"] == "Check the figures."
    now = work.look_up("jethro/task/task-a@2")
    assert now["current"] and work.task_at("task-a", 2)["reworded_because"] == "Once was too few."
    assert _code(work.look_up, "jethro/task/task-a@3") == "task.revision"
    # Someone who still uses the earlier words is shown the task.
    assert work.task_candidates("Check the figures.")["candidates"][0]["shares"] == [{"what": "earlier wording"}]
    # The question it arose from leads to it, whatever the words.
    found = work.establish_task("Look at the numbers.", because="x", arises_from="abigail:mind-1/question/q-1@2")
    assert found["status"] == "undecided" and found["candidates"][0]["shares"][0]["what"] == "reference"


def test_a_suggestion_to_somebody_else_is_the_same_task_and_no_commitment(work):
    work.establish_task("Check the figures.", because="Ada knows them.", identity="proposes", task_id="task-a",
                        participant="ada", intent=SHIP)
    card = work.navigate("task-a", participant="ada", intent=SHIP)
    aspects = {row["aspect"] for row in card["aspects"]}
    assert "suggested" in aspects and "undertaken" not in aspects
    assert len(work.store.load()["tasks"]) == 1


def test_a_retry_makes_no_second_task(work):
    sent = dict(statement="Send the paper.", because="It is ready.", identity="follows", task_id="task-a",
                delivery_id="mind-1-7")
    first = work.establish_task(**sent)
    held = work.store.load()
    assert work.establish_task(**sent) == {**first, "created": False} and work.store.load() == held
    assert _code(work.establish_task, **{**sent, "statement": "Other."}) == "delivery.conflict"


def test_reopening_and_superseding(work):
    work.record_realisation("task-a", summary="Checked.", because="Done.", intent=SHIP)
    work.establish_task("Check the figures.", because="A row was added.", identity="reopens", task_id="task-a", intent=SHIP)
    assert work.realisation("task-a", intent=SHIP)["status"] == "under_reconsideration"
    new = work.establish_task("Rebuild the table.", because="It replaces the check.", identity="supersedes", task_id="task-a")
    assert work.realisation("task-a")["status"] == "superseded"
    assert work.navigate(new["task_id"])["task"]["revision"] == 1


def test_a_doubt_is_kept_and_settled_later(work):
    made = work.establish_task("Verify the numbers.", because="It may be the same check.", identity="uncertain",
                               task_id="task-a", intent=KEEP)["task_id"]
    work.rest_on(made, "ed:c-1/passage/p-1@1", because="It quotes it.")
    work.undertake(made, "ada", because="I will.")
    assert [rel["kind"] for rel in work.traverse(made, kind="may_be_same_as")] == ["may_be_same_as"]
    told = work.settle_identity("task-a", made, same=True, because="Both mean table 2.")
    assert {row["kind"] for row in told["carried"]} == {"serves_intent", "rests_on", "pertinence"}
    # Ada undertook the other one, and has not been made to undertake this one.
    assert told["left_where_it_was"] == [{"kind": "undertaken_by", "target": "ada"}]
    assert work.look_up(f"jethro/task/{made}")["same_as"] == "jethro/task/task-a"
    assert not work.traverse(made, kind="may_be_same_as")
    assert "task-a" in work.reference_changed("ed:c-1/passage/p-1@2", because="Corrected.")["not_realised"]
    other = work.establish_task("Verify the numbers again.", because="x", identity="uncertain", task_id="task-a")["task_id"]
    work.settle_identity("task-a", other, same=False, because="It means table 3.")
    assert work.traverse(other, kind="distinct_from") and work.realisation(other)["status"] == "open"


def test_the_judgement_needs_its_task(work):
    for wrong in ({"identity": "same"}, {"identity": "distinct", "task_id": "task-a"}, {"identity": "perhaps"},
                  {"identity": "extends", "task_id": "task-a"}, {"identity": "proposes", "task_id": "task-a", "intent": SHIP}):
        before = work.store.load()
        assert _code(work.establish_task, "x", because="x", **wrong) == "task.identity"
        assert work.store.load() == before


def test_a_mind_may_judge_identity_and_not_commit_a_person(tmp_path):
    engine = Engine(JsonStore(tmp_path / "w.json"), clock=Clock())
    engine.add_participant("ada", "Ada", "human")
    engine.add_participant("mind", "Mind", "digital_mind")
    mind = Engine(JsonStore(tmp_path / "w.json"), clock=Clock(), caller=Caller("mind", "the host runs this mind"))
    made = mind.establish_task("Check it.", because="It matters.", participant="ada")["task_id"]
    item = mind.project("all", participant="ada")["items"][0]
    assert item["task_id"] == made and item["distinctions"]["recommendation"]
    assert not item["distinctions"]["established_commitment"]


def test_references_to_what_every_component_owns(work):
    """One form for all of them, with the mind or workspace, the exact revision, and no copy."""
    owned = {
        "abigail:mind-1/memory/u-1@3": "a mind's understanding", "abigail:mind-2/memory/u-1@3": "another mind's",
        "deborah/definition/" + "ab" * 32: "a process", "tirzah:log-1/entity/e%20%40@17": "a record",
        "mahalath:run-1/finding/f-1@2": "a finding", "scl:jethro/requirement/requirement-x@9a0e": "a requirement",
        "ed:corpus-1/passage/John%203:16@4": "a passage", "jethro:ws-2/task/task-a@2": "another workspace's task",
    }
    for ref in owned:
        work.rest_on("task-a", ref, because="It relies on it.")
    seen = {row["ref"] for row in work.navigate("task-a")["references"] if row["relationship"] == "rests_on"}
    assert seen == set(owned)
    for ref in owned:
        found = work.look_up(ref)
        if ref.startswith("jethro"):  # held elsewhere, and this workspace says where to ask
            assert (found["held"], found["ask"]) == (False, "jethro:ws-2")
        else:
            assert found["held"] and found["tasks"][0]["revision"] == (ref.rpartition("@")[2] if "@" in ref else None)
    work.state_instance("jethro", "ws-1", because="So others can name it.")
    assert work.navigate("task-a")["task"]["ref"] == "jethro:ws-1/task/task-a"
    assert work.look_up("jethro:ws-1/task/task-a")["held"] and work.look_up("jethro/intent/intent-ship")["held"]
