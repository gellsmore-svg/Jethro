"""The surface Abigail and Noah are meant to rely on."""

from __future__ import annotations

from jethro.contracts import CAPABILITIES, EXPLANATION_FIELDS, missing_navigation_fields, public_contract
from jethro.engine import Engine

ADA, MIND = "participant-ada", "participant-mind"


def test_every_operation_in_the_contract_exists():
    named = [operation for _, operations, _ in CAPABILITIES for operation in operations]
    assert all(callable(getattr(Engine, operation)) for operation in named)
    assert len(named) == len(set(named))
    assert public_contract()["capabilities"][0]["name"] == "discover_tasks"


def test_a_digital_mind_works_through_the_public_surface(engine):
    """Discover, establish, recommend, undertake, record, reconsider and explain."""
    engine.add_participant(ADA, "Ada", "human")
    engine.add_participant(MIND, "Mind", "digital_mind")
    engine.add_intent("intent-publish", "Publish the paper.", holder=ADA)
    engine.add_circumstance("circumstance-review", "A reviewer asked about the data.")
    with engine.batch():
        engine.add_task("Check the data.", task_id="task-check", basis="inferred", origin="A reviewer's question.")
        engine.relate("arises_from", "task-check", "circumstance-review", reason="It was asked.")
        engine.relate("serves_intent", "task-check", "intent-publish", reason="Publishing needs sound data.")
        engine.set_pertinence("task-check", scope="*", status="pertinent", because="The reply is due.")
        engine.add_task("Send the reply.", task_id="task-reply", basis="recommended")
        engine.set_pertinence("task-reply", scope="*", status="pertinent", because="The reviewer is waiting.")
        engine.relate("depends_on", "task-reply", "task-check", reason="The reply reports the check.")
        engine.propose_for("task-reply", ADA, because="Ada knows the reviewer.")
    assert engine.store.load()["revision"] == 5

    reply = engine.explain("task-reply", participant=ADA)
    assert set(reply) == set(EXPLANATION_FIELDS)
    assert reply["undertaken_by"] == []
    assert [row["participant_id"] for row in reply["recommended_to"]] == [ADA]
    assert reply["preventing_progress"]["waiting_on"][0]["task_id"] == "task-check"

    engine.undertake("task-check", MIND, because="The mind can check it.")
    engine.begin("task-check", MIND, because="Started.")
    check = engine.explain("task-check", participant=MIND)
    assert check["whose_intent"][0]["holder"] == ADA
    assert check["why_it_exists"]["arose_from"][0]["circumstance_id"] == "circumstance-review"
    assert check["why_pertinent_now"]["because"] == "The reply is due."
    assert check["happening_now"]["executions"][0]["status"] == "in_progress"
    assert [row["task_id"] for row in check["may_affect"]] == ["task-reply"]

    engine.record_process_run("task-check", {"terminal": "completed"}, because="The script ran.")
    assert engine.explain("task-check")["realisation"]["standing"] == "open"
    assert len(engine.explain("task-check")["realisation"]["other_evidence"]) == 1
    engine.record_realisation("task-check", summary="The data are sound.", because="Checked.")
    engine.undertake("task-reply", ADA, because="Ada accepts.")
    engine.record_realisation("task-reply", summary="Sent.", because="Sent.")

    engine.reconsider("task-check", because="A second file was found.", evidence=["file-2"])
    reply = engine.explain("task-reply")
    assert reply["being_reconsidered"][0]["path"] == ["task-check", "task-reply"]
    assert reply["realisation"]["evidence"]
    assert reply["what_changed"][-1]["kind"] == "reconsideration_pertinent"
    assert not missing_navigation_fields(engine.navigate("task-reply"))
