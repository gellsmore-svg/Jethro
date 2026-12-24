"""One task, as a future navigator would need to see it.

The card is a projection of the workspace. It does not invent a second record.
"""

from __future__ import annotations

from typing import Any

from jethro.errors import JethroError
from jethro.projection import blocking_dependencies, explain


def card(workspace: dict[str, Any], task_id: str, *, participant: str | None = None) -> dict[str, Any]:
    task = workspace["tasks"].get(task_id)
    if task is None:
        raise JethroError("task.missing", f"unknown task {task_id}")
    rels = [
        rel for rel in workspace["relationships"].values()
        if rel["status"] == "active" and (rel["source"] == task_id or rel["target"] == task_id)
    ]
    purposes = []
    arose = []
    participants = []
    related = []
    processes = []
    evidence = []
    enabling = []
    for rel in rels:
        other = rel["target"] if rel["source"] == task_id else rel["source"]
        direction = "out" if rel["source"] == task_id else "in"
        if rel["kind"] == "serves_intent" and direction == "out":
            intent = workspace["intents"].get(other)
            if intent:
                purposes.append({"intent_id": other, "statement": intent["statement"], "reason": rel["reason"]})
        elif rel["kind"] == "contributes_to_outcome" and direction == "out":
            outcome = workspace["outcomes"].get(other)
            if outcome:
                purposes.append({"outcome_id": other, "statement": outcome["statement"], "reason": rel["reason"]})
        elif rel["kind"] == "arises_from" and direction == "out":
            circumstance = workspace["circumstances"].get(other)
            if circumstance:
                arose.append({"circumstance_id": other, "statement": circumstance["statement"], "reason": rel["reason"]})
        elif rel["kind"] in {"proposed_for", "undertaken_by"} and direction == "out":
            person = workspace["participants"].get(other)
            participants.append({
                "participant_id": other,
                "name": None if person is None else person["name"],
                "kind": None if person is None else person["kind"],
                "role": "undertaken" if rel["kind"] == "undertaken_by" else "proposed",
                "reason": rel["reason"],
            })
        elif rel["kind"] == "realised_by" and direction == "out":
            processes.append(_process(workspace, rel))
        elif rel["kind"] == "evidenced_by" and direction == "out":
            evidence.append(_evidence(workspace, rel))
        elif rel["kind"] == "enables" and direction == "out":
            enabling.append({
                "task_id": other,
                "blocking": rel["blocking"],
                "reason": rel["reason"],
            })
        elif other in workspace["tasks"]:
            related.append({
                "task_id": other,
                "kind": rel["kind"],
                "family": rel["family"],
                "direction": direction,
                "blocking": rel["blocking"],
                "reason": rel["reason"],
            })
    pertinence = [
        {
            "scope": row["scope"],
            "status": row["status"],
            "basis": row["basis"],
            "because": row["because"],
        }
        for row in workspace["pertinences"].values()
        if row["active"] and row["task_id"] == task_id
    ]
    history = [event for event in workspace["events"] if event.get("task_id") == task_id]
    return {
        "schema": "jethro.navigation.v1",
        "task": {
            "id": task["id"],
            "statement": task["statement"],
            "basis": task["basis"],
            "origin": task["origin"],
        },
        "purpose": purposes,
        "participants": participants,
        "related_tasks": related,
        "realising_process": processes[0] if processes else None,
        "realising_processes": processes,
        "dependencies": blocking_dependencies(workspace, task_id),
        "enabling": enabling,
        "pertinence": pertinence,
        "actionability": explain(workspace, task_id, participant),
        "history": history,
        "evidence": evidence,
        "arose_from": arose,
    }


def _process(workspace: dict, rel: dict) -> dict:
    definition = workspace["definitions"].get(rel["target"], {})
    detail = rel.get("detail") or {}
    return {
        "binding_id": rel["id"],
        "definition_id": rel["target"],
        "mode": detail.get("mode"),
        "instance_id": detail.get("instance_id"),
        "steps": detail.get("steps") or [],
        "process_name": definition.get("process_name"),
        "plan_id": definition.get("plan_id"),
        "plan_revision": definition.get("plan_revision"),
        "content_sha256": definition.get("content_sha256"),
        "reason": rel["reason"],
    }


def _evidence(workspace: dict, rel: dict) -> dict:
    detail = rel.get("detail") or {}
    run = workspace["runs"].get(rel["target"])
    result = workspace["results"].get(rel["target"])
    body = run or result or {}
    return {
        "id": rel["target"],
        "kind": detail.get("kind") or ("process_run" if run else "result"),
        "establishes_outcome": bool(detail.get("establishes_outcome")),
        "summary": body.get("summary") or body.get("terminal") or rel["reason"],
        "reason": rel["reason"],
    }
