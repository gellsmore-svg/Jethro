"""An understanding changes in one component. Which work has to be looked at again, for whom, and why?

    python examples/changed_understanding.py

Nothing here calls a model or another program. The two references stand for a
memory held by Abigail and a requirement held by SCL.
"""

from __future__ import annotations

import json

from jethro import Caller, Engine, JsonStore, call


def main() -> dict:
    store = JsonStore()
    ada = Engine(store, caller=Caller("participant-ada", "local login"))
    mind = Engine(store, caller=Caller("participant-mind", "the host runs this mind"))
    ada.add_participant("participant-ada", "Ada", "human")
    ada.add_participant("participant-mind", "Mind", "digital_mind")
    ada.add_intent("intent-publish", "Publish the paper.", holder="participant-ada")
    ada.add_intent("intent-archive", "Keep the data for others.", holder="participant-ada")

    # The mind projects work. That commits nobody.
    with mind.batch():
        mind.add_task("Check the figures.", task_id="task-check", basis="inferred")
        mind.add_task("Write the summary.", task_id="task-summary", basis="recommended")
        mind.relate("depends_on", "task-summary", "task-check", reason="It reports the figures.")
        for name in ("task-check", "task-summary"):
            mind.relate("serves_intent", name, "intent-publish", reason="The paper contains it.")
            mind.relate("serves_intent", name, "intent-archive", reason="The archive contains it.")
            mind.set_pertinence(name, scope="*", status="pertinent", because="Both purposes use it.")
        mind.rest_on("task-check", "abigail:memory:claim-8@1", because="It takes this as given.")
        mind.rest_on("task-summary", "scl:requirement:paper::plain-words@1", because="It has to meet this.")
        mind.propose_for("task-check", "participant-ada", because="Ada knows the data.")

    # Ada and the mind both take it on and work together. One result comes from both.
    executions = []
    for engine, name in ((ada, "participant-ada"), (mind, "participant-mind")):
        engine.undertake("task-check", name, because="I will.")
        executions.append(engine.begin(
            "task-check", name, because="Started.", joins=executions[0]["id"] if executions else None,
        ))
        engine.finish("task-check", name, because="Finished.")
    ada.record_realisation(
        "task-check", summary="The figures are sound.", because="We agree.",
        execution_ids=[row["id"] for row in executions],
    )
    ada.record_realisation("task-summary", summary="Written.", because="It is complete.")

    # Two pieces of evidence arrive in the same words, and one of them arrives twice.
    for evidence in ("ed:note:n-1@1", "ed:note:n-2@1", "ed:note:n-1@1"):
        changed = call(mind, "reference_changed", {
            "reference": "abigail:memory:claim-8@2", "because": "A source was withdrawn.",
            "evidence": [evidence], "intent": "intent-publish",
        })["result"]
    # A requirement changes too, for everyone.
    mind.reference_changed("scl:requirement:paper::plain-words@2", because="The reading age was lowered.")

    # Looked at again for the archive only. The question asked for publishing stays open.
    ada.confirm("task-summary", because="The archive has no reading age.", intent="intent-archive")

    def standing(task_id: str) -> dict:
        return {name: ada.realisation(task_id, intent=f"intent-{name}")["status"] for name in ("publish", "archive")}

    why = ada.explain("task-summary", intent="intent-publish")
    return {
        "tasks_reached": [note["task_id"] for note in changed["reconsiderations"]],
        "evidence_kept": changed["reconsiderations"][0]["evidence"],
        "task-check": standing("task-check"),
        "task-summary": standing("task-summary"),
        "why_the_summary_is_being_reconsidered_for_publishing": [
            {"because": row["because"], "path": row["path"]} for row in why["being_reconsidered"]
        ],
        "what_bears_on_which_to_do_first": ada.compare(
            ["task-check", "task-summary"], intent="intent-publish")["differs_in"],
        "events_by_caller": {
            name: sum(1 for event in store.load()["events"] if event["by"]["participant_id"] == name)
            for name in ("participant-ada", "participant-mind")
        },
    }


if __name__ == "__main__":
    print(json.dumps(main(), indent=2))
