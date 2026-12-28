"""Priority is a comparison in a context, with its reasons. It is never a score."""

from __future__ import annotations

import pytest

from jethro.errors import JethroError

ADA, MIND = "participant-ada", "participant-mind"
A, B, C, D = "task-a", "task-b", "task-c", "task-d"


def why(tier="foundational", weighs="dependency", because="Three accounts rest on it."):
    return [{"tier": tier, "weighs": weighs, "because": because}]


@pytest.fixture
def mind(engine):
    engine.add_participant(ADA, "Ada", "human")
    engine.add_participant(MIND, "Mind", "digital_mind")
    for name in "book", "talk":
        engine.add_intent(f"intent-{name}", f"Finish the {name}.", holder=ADA)
    for task in (A, B, C, D):
        engine.add_task(f"Look into {task}.", task_id=task)
        engine.set_pertinence(task, scope="*", status="pertinent", because="It is open.")
    return engine


def groups(engine, **about):
    return [{row["task_id"] for row in group} for group in engine.order(**about)["groups"]]


def test_what_nothing_tells_apart_is_not_ranked(mind):
    assert groups(mind) == [{A, B, C, D}]
    mind.prefer(C, A, because="A builds on it.", reasons=why())
    assert groups(mind) == [{B, C, D}, {A}]
    found = mind.order()
    assert found["next"] in (B, C, D) and "not told apart" in found["note"]
    assert next(row for row in found["groups"][1])["after"][0]["because"] == "A builds on it."


def test_the_order_belongs_to_a_context(mind):
    mind.prefer(A, B, because="The book opens with it.", reasons=why("intentional", "value", "It is the first chapter."), intent="intent-book")
    mind.prefer(B, A, because="The talk needs only this.", reasons=why("intentional", "timeliness", "The talk is on Friday."), intent="intent-talk")
    assert groups(mind, intent="intent-book", task_ids=[A, B]) == [{A}, {B}]
    assert groups(mind, intent="intent-talk", task_ids=[A, B]) == [{B}, {A}]
    assert groups(mind, task_ids=[A, B]) == [{A, B}] and mind.order()["contradictions"] == []


def test_what_something_waits_for_goes_before_it_and_inherits_its_place(mind):
    mind.prefer(A, C, because="It matters more.", reasons=why())
    mind.relate("depends_on", A, B, reason="It needs the result.")
    assert groups(mind, task_ids=[A, B, C]) == [{B}, {A}, {C}]
    row = mind.order()["groups"][1][0]
    assert row["task_id"] == A and not row["ready"]
    mind.undertake(B, MIND, because="Mine.")
    mind.record_realisation(B, summary="Done.", because="Enough.", evidence=["memory-1"], holds_everywhere_because="It is one fact.")
    assert groups(mind, task_ids=[A, B, C]) == [{A}, {C}]


def test_a_judgement_is_changed_alone_and_the_earlier_one_stays_in_the_history(mind):
    mind.prefer(A, B, because="First thought.", reasons=why())
    other = mind.prefer(C, D, because="Another matter.", reasons=why())
    mind.prefer(B, A, because="On reflection.", reasons=why("domain", "dissonance", "Two sources clash."))
    assert groups(mind, task_ids=[A, B]) == [{B}, {A}]
    rels = mind.store.load()["relationships"]
    assert rels[other["id"]]["status"] == "active"
    assert [rel["reason"] for rel in rels.values() if rel["kind"] == "goes_before" and rel["status"] == "retired"] == ["First thought."]
    count = len(mind.store.load()["events"])
    mind.prefer(C, D, because="Another matter.", reasons=why())  # said again, it is no change
    assert len(mind.store.load()["events"]) == count


def test_a_circle_is_shown_and_not_settled(mind):
    for first, then in ((A, B), (B, C), (C, A)):
        mind.prefer(first, then, because=f"{first} before {then}.", reasons=why())
    mind.prefer(A, D, because="In any case.", reasons=why())
    found = mind.order()
    assert [{row["task_id"] for row in group} for group in found["groups"]] == [{A, B, C}, {D}]
    assert found["contradictions"][0]["tasks"] == [A, B, C] and len(found["contradictions"][0]["because"]) == 3


def test_a_situation_passes_and_changed_evidence_reopens_only_what_cites_it(mind):
    mind.prefer(A, B, because="Ada is here today.", reasons=why("situational", "timeliness", "Only today."), holds_until="2026-12-01T00:00:00Z")
    mind.prefer(C, D, because="It underlies it.", reasons=why(), evidence=["memory:u-1@1"])
    early = mind.order(now="2026-11-30T00:00:00Z")
    assert early["lapsed"] == [] and len(early["groups"]) == 2
    late = mind.order(now="2026-12-02T00:00:00Z", changed=lambda ref: ref == "memory:u-1@1")
    assert [row["first"] for row in late["lapsed"]] == [A] and [(row["first"], row["changed"]) for row in late["look_again"]] == [(C, ["memory:u-1@1"])]
    assert [{row["task_id"] for row in group} for group in late["groups"]] == [{A, B, C}, {D}]


def test_what_is_always_passed_over_is_named(mind):
    for number in range(3):
        task = f"task-new-{number}"
        mind.add_task("Something newer.", task_id=task)
        mind.set_pertinence(task, scope="*", status="pertinent", because="New.")
        mind.prefer(task, A, because="It came up.", reasons=why("situational", "timeliness", "Asked today."))
        mind.undertake(task, MIND, because="Mine.")
        mind.begin(task, MIND, because="Now.")
    found = mind.order(task_ids=[A, "task-new-0"])
    row = next(row for group in found["groups"] for row in group if row["task_id"] == A)
    assert row["passed_over"] == 3 and found["overlooked"] == [A]
    mind.undertake(A, MIND, because="Mine.")
    mind.begin(A, MIND, because="At last.")
    assert mind.order(task_ids=[A])["overlooked"] == []


def test_reasons_are_words_and_newness_is_not_worth(mind):
    for reasons in ([], None, "because", [{"tier": "x", "weighs": "value", "because": "y"}], [{"tier": "domain", "weighs": "luck", "because": "y"}], why(because="0.9"), why(because="90%"),
                    why(weighs="recency"), why(weighs="repetition") + why(weighs="capacity")):
        with pytest.raises(JethroError):
            mind.prefer(A, B, because="Because.", reasons=reasons)
    mind.prefer(A, B, because="Said often, and it clashes.", reasons=why(weighs="repetition") + why(weighs="dissonance"))
    with pytest.raises(JethroError):
        mind.relate("goes_before", A, B, reason="No reasons.")
    with pytest.raises(JethroError):
        mind.prefer(A, A, because="Itself.", reasons=why())
    with pytest.raises(JethroError):
        mind.prefer(A, B, because="Until.", reasons=why(), holds_until="soon")


def test_what_is_finished_or_not_pertinent_is_left_out(mind):
    mind.set_pertinence(D, scope="*", status="deferred", because="Later.")
    mind.prefer(D, A, because="It was before.", reasons=why())
    assert groups(mind) == [{A, B, C}]
