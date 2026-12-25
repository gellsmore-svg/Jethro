"""One task can be several things at once, and each has its own reason."""

from __future__ import annotations

import pytest

from jethro.contracts import ASPECTS, PROJECTED_TASK_FIELDS, PROJECTION_FIELDS, VIEWS
from jethro.errors import JethroError

ADA, MIND = "participant-ada", "participant-mind"
SHIP, KEEP = "intent-ship", "intent-archive"


@pytest.fixture
def work(engine):
    engine.add_participant(ADA, "Ada", "human")
    engine.add_participant(MIND, "Mind", "digital_mind")
    engine.add_intent(SHIP, "Ship it.", holder=ADA)
    engine.add_intent(KEEP, "Keep a record.", holder=ADA)
    engine.add_outcome("outcome-shipped", "It is with customers.", intent_id=SHIP)
    for name in ("test", "build", "announce", "survey"):
        engine.add_task(f"{name.title()} it.", task_id=f"task-{name}")
    engine.relate("contributes_to_outcome", "task-build", "outcome-shipped", reason="There must be something to ship.")
    engine.relate("serves_intent", "task-build", KEEP, reason="The build is what is kept.")
    engine.relate("depends_on", "task-test", "task-build", reason="It tests the build.")
    engine.relate("depends_on", "task-announce", "task-test", reason="Announce what works.")
    engine.set_pertinence("task-build", intent=SHIP, status="pertinent", because="Customers wait for it.",
                          degree="needed before anything else", evidence=["ticket-9"],
                          respects={"consequentiality": "Two customers leave without it."})
    engine.set_pertinence("task-build", intent=KEEP, status="deferred", because="The archive opens in spring.")
    for name in ("test", "announce"):
        engine.set_pertinence(f"task-{name}", scope="*", status="pertinent", because="Part of shipping.")
    engine.set_pertinence("task-survey", scope="*", status="unnecessary", because="The market is known.")
    return engine


def _aspects(engine, task_id, **context):
    item = next(row for row in engine.project("all", **context)["items"] if row["task_id"] == task_id)
    return {row["aspect"]: row["because"] for row in item["aspects"]}


def test_aspects_overlap_and_each_says_why(work):
    work.propose_for("task-build", ADA, because="Ada knows the tools.", proposed_by=MIND)
    assert _aspects(work, "task-build", intent=SHIP, participant=ADA) == {
        "pertinent": ["Customers wait for it."], "suggested": [f"{ADA}: Ada knows the tools."],
    }
    work.undertake("task-build", ADA, because="Mine.")
    work.begin("task-build", ADA, because="Compiling.")
    assert set(_aspects(work, "task-build", intent=SHIP)) == {"pertinent", "undertaken", "actionable", "in progress"}
    assert _aspects(work, "task-test") == {
        "pertinent": ["Part of shipping."], "blocked": [f"waiting on task-build ({ADA}): Build it."],
    }
    assert _aspects(work, "task-survey") == {"no longer pertinent": ["The market is known."]}
    work.finish("task-build", ADA, because="Compiled.")
    work.record_realisation("task-build", summary="Built.", because="It runs.", intent=SHIP)
    assert _aspects(work, "task-build", intent=SHIP)["realised"] == ["It runs."]
    assert "blocked" not in _aspects(work, "task-test", intent=SHIP)
    assert "blocked" in _aspects(work, "task-test")
    work.reconsider("task-build", because="It crashed.", intent=SHIP)
    assert {"pertinent", "undertaken", "actionable", "requires reconsideration"} == set(
        _aspects(work, "task-build", intent=SHIP))
    work.add_task("Build it again.", task_id="task-rebuild")
    work.supersede("task-build", because="Rebuilt from new sources.", successor_id="task-rebuild")
    assert _aspects(work, "task-build", intent=SHIP)["no longer pertinent"] == ["Rebuilt from new sources."]


def test_every_aspect_and_view_is_declared(work):
    work.relate("depends_on", "task-build", "task-announce", reason="A loop.")
    for view in VIEWS:
        found = work.project(view, participant=ADA, intent=SHIP)
        assert tuple(sorted(found)) == tuple(sorted(PROJECTION_FIELDS))
        for item in found["items"]:
            assert set(item) == set(PROJECTED_TASK_FIELDS)
            assert item["reasons"]
            assert {row["aspect"] for row in item["aspects"]} <= set(ASPECTS)
    blocked = work.project("blocked", intent=SHIP)["items"]
    assert {item["task_id"] for item in blocked} == {"task-build", "task-test", "task-announce"}
    assert any("blocking cycle" in reason["text"] for reason in blocked[0]["reasons"])


def test_a_task_is_shown_with_the_reasons_of_each_intent(work):
    item = next(row for row in work.project("all")["items"] if row["task_id"] == "task-build")
    seen = {row["intent_id"]: row for row in item["by_intent"]}
    assert (seen[SHIP]["pertinence"], seen[KEEP]["pertinence"]) == ("pertinent", "deferred")
    assert seen[SHIP]["degree"] == "needed before anything else" and seen[KEEP]["degree"] is None
    assert seen[SHIP]["because"] == ["Customers wait for it."] and seen[SHIP]["through_outcome"] == "outcome-shipped"
    assert seen[KEEP]["serves"] == "The build is what is kept."
    work.record_realisation("task-build", summary="Built.", because="It runs.", intent=SHIP)
    seen = {row["intent_id"]: row["outcome"] for row in work.navigate("task-build")["by_intent"]}
    assert seen == {SHIP: "realised", KEEP: "open"}


def test_views_are_narrowed_by_outcome_relationship_evidence_and_reliance(work):
    def ids(**filters):
        return {item["task_id"] for item in work.project("all", **filters)["items"]}

    assert ids(outcome="outcome-shipped") == {"task-build"}
    assert ids(related_to="task-test") == {"task-build", "task-announce"}
    assert ids(relationship="depends_on") == {"task-build", "task-test", "task-announce"}
    assert ids(relationship="serves_intent", related_to=KEEP) == {"task-build"}
    assert ids(relies_on="task-build") == {"task-test", "task-announce"}
    assert ids(relies_on="task-build", related_to="task-test") == {"task-announce"}
    assert ids(evidence="ticket-9") == {"task-build"} and ids(evidence="ticket-1") == set()
    work.record_result("task-test", summary="Three fail.", because="Run.", evidence=["log-3"])
    assert ids(evidence="log-3") == {"task-test"}
    link = work.rest_on("task-test", "scl:requirement:product::speed", because="It tests that.")
    assert ids(relies_on=link["target"]) == {"task-test", "task-announce"}
    found = work.project("blocked", relies_on="task-build")
    assert {item["task_id"] for item in found["items"]} == {"task-test", "task-announce"}
    assert [reason["code"] for reason in found["items"][0]["reasons"]] == ["blocked", "relies_on"]
    assert found["narrowed_by"] == {"relies_on": "task-build"}
    assert work.project("all", limit=1)["total"] == 4
    with pytest.raises(JethroError):
        ids(outcome="outcome-none")


def test_relative_priority_is_explained_and_not_scored(work):
    found = {row["factor"]: row for row in work.navigate("task-build", intent=SHIP)["factors"]}
    assert found["degree"]["because"] == "needed before anything else"
    assert found["consequentiality"]["because"] == "Two customers leave without it."
    assert found["others wait for it"]["task_ids"] == ["task-test", "task-announce"]
    assert found["degree"]["assessment_id"].startswith("pert-")
    side = work.compare(["task-build", "task-test"], intent=SHIP)
    assert "consequentiality" in side["differs_in"] and "cannot proceed yet" in side["differs_in"]
    assert not any(isinstance(value, (int, float)) for row in side["tasks"] for f in row["factors"] for value in f.values())
    assert "score" not in str(side) and "rank" in side["note"]
    with pytest.raises(JethroError):
        work.compare(["task-build"])
