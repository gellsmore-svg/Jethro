"""The collaborative introduction, including the circumstance change."""

from __future__ import annotations

import pytest

pytest.importorskip("deborah")

from jethro.errors import JethroError
from jethro.scenario import run_scenario


def _set(values):
    return set(values)


def test_projections_update_without_losing_tasks():
    report = run_scenario()
    assert report["definition"]["process_name"] == "ShapeSpecification"
    assert report["definition"]["accepted_dependencies"]
    assert report["after_process_run"]["establishes_outcome"] is False
    assert report["after_process_run"]["realised"] is False
    assert report["after_process_run"]["review_waiting"] is True
    assert report["after_process_run"]["terminal"] == "complete"

    before = report["before"]
    assert _set(before["human_pertinent"]) == _set(before["mind_pertinent"]) == {
        "task-draft-spec", "task-review-spec", "task-implement", "task-market-scan",
    }
    assert _set(before["human_proposed"]) == {"task-review-spec", "task-implement"}
    assert before["human_undertaken"] == []
    assert _set(before["mind_undertaken"]) == {"task-draft-spec", "task-implement"}
    assert _set(before["intent"]) == {
        "task-draft-spec", "task-review-spec", "task-implement", "task-market-scan",
    }
    assert before["shared"] == []
    assert before["involved"] == ["task-implement"]
    assert before["actionable"] == ["task-draft-spec"]
    assert before["actionable_mind"] == ["task-draft-spec"]
    assert _set(before["waiting"]) == {"task-review-spec", "task-implement"}
    assert before["deferred"] == ["task-announce"]
    assert before["unnecessary"] == []

    outcome = report["after_outcome"]
    assert outcome["draft_realised"] is True
    assert outcome["review_waiting"] is False
    assert outcome["review_actionable_for_human"] is False
    assert outcome["review_proposed"] is True
    assert outcome["implement_waiting"] is True

    after = report["after"]
    assert _set(after["human_pertinent"]) == {
        "task-draft-spec", "task-review-spec", "task-implement", "task-announce", "task-name-product",
    }
    assert _set(after["mind_pertinent"]) == {
        "task-draft-spec", "task-review-spec", "task-implement", "task-announce",
    }
    assert "task-name-product" not in after["mind_pertinent"]
    assert "task-market-scan" not in after["human_pertinent"]
    assert _set(after["human_proposed"]) == {
        "task-review-spec", "task-implement", "task-announce", "task-name-product",
    }
    assert after["human_undertaken"] == []
    assert _set(after["intent"]) == {
        "task-draft-spec", "task-review-spec", "task-implement", "task-announce",
    }
    assert "task-name-product" not in after["intent"]
    assert "task-market-scan" not in after["intent"]
    assert after["shared"] == []
    assert after["involved"] == ["task-implement"]
    assert after["actionable"] == []
    assert _set(after["waiting"]) == {"task-implement", "task-announce"}
    assert after["deferred"] == []
    assert after["unnecessary"] == ["task-market-scan"]
    assert report["ids_unchanged"] is True
    assert report["task_ids"] == [
        "task-announce", "task-draft-spec", "task-implement",
        "task-market-scan", "task-name-product", "task-review-spec",
    ]
    assert "process_run_recorded" in report["draft_history_kinds"]
    assert "outcome_realised" in report["draft_history_kinds"]
    assert report["after"]["recent"][0] == "task-announce"

    review = report["navigation"]["task-review-spec"]
    assert review["realising_process"] is None
    assert review["actionability"]["actionable"] is False
    assert review["dependencies"][0]["task_id"] == "task-draft-spec"
    assert review["dependencies"][0]["met"] is True
    assert review["participants"][0]["role"] == "proposed"
    draft = report["navigation"]["task-draft-spec"]
    assert draft["realising_process"]["process_name"] == "ShapeSpecification"
    assert draft["realising_process"]["mode"] == "process"
    flags = {item["kind"]: item["establishes_outcome"] for item in draft["evidence"]}
    assert flags["process_run"] is False
    assert flags["result"] is True
    name = report["navigation"]["task-name-product"]
    scopes = {row["scope"]: row["status"] for row in name["pertinence"]}
    assert scopes["*"] == "potential"
    assert scopes["participant-human"] == "pertinent"
    scan = report["navigation"]["task-market-scan"]
    assert {row["status"] for row in scan["pertinence"]} == {"unnecessary"}
    assert len(scan["arose_from"]) == 2
    announce = report["navigation"]["task-announce"]
    assert announce["actionability"]["waiting"] is True
    assert announce["dependencies"][0]["met"] is False


def test_the_human_has_not_undertaken_the_suggested_review(engine):
    report = run_scenario(engine)
    with pytest.raises(JethroError) as raised:
        engine.begin("task-review-spec", "participant-human", because="The suggestion is not acceptance.")
    assert raised.value.code == "authority.not_undertaken"
    engine.begin("task-draft-spec", "participant-mind", because="The mind had already undertaken the draft.")
    assert report["ids_unchanged"] is True
