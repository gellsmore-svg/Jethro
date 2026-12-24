"""One task, as a future navigator would need to see it.

The card is a projection of the workspace. It does not invent a second record.
"""

from __future__ import annotations

from typing import Any

from jethro.errors import JethroError
from jethro.projection import blocking_cycles, blocking_dependencies, explain, standing_of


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
    contributions = []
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
        elif rel["kind"] == "contributes_as" and direction == "out":
            person = workspace["participants"].get(other)
            contributions.append({
                "participant_id": other,
                "name": None if person is None else person["name"],
                "mode": (rel.get("detail") or {}).get("mode"),
                "purpose": (rel.get("detail") or {}).get("purpose"),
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
            "context": row.get("context"),
            "respects": dict(row.get("respects") or {}),
            "degree": row.get("degree"),
            "evidence": list(row.get("evidence") or []),
            "active": True,
        }
        for row in workspace["pertinences"].values()
        if row["active"] and row["task_id"] == task_id
    ]
    history = [event for event in workspace["events"] if event.get("task_id") == task_id]
    realisation = workspace["realisations"].get(task_id)
    successors = [
        rel["source"] for rel in rels
        if rel["kind"] == "succeeds" and rel["target"] == task_id and rel["source"] != task_id
    ]
    predecessors = [
        rel["target"] for rel in rels
        if rel["kind"] == "succeeds" and rel["source"] == task_id
    ]
    recurrence = [
        rel["target"] for rel in rels if rel["kind"] == "instance_of" and rel["source"] == task_id
    ]
    executions = [
        {
            "id": row["id"],
            "participant_id": row["participant_id"],
            "status": row["status"],
            "contribution": row.get("contribution"),
            "purpose": row.get("purpose"),
            "redundancy": row.get("redundancy"),
            "because": row.get("because"),
            "at": row.get("at"),
        }
        for row in workspace["executions"].values()
        if row.get("task_id") == task_id
    ]
    conditions = [
        {
            "id": condition["id"],
            "effect": condition["effect"],
            "scope": condition["scope"],
            "status": condition["status"],
            "when": condition["when"],
            "recurring": bool(condition.get("recurring")),
            "because": condition["because"],
        }
        for condition in workspace["conditions"].values()
        if condition["task_id"] == task_id
    ]
    dissonance = [cycle for cycle in blocking_cycles(workspace) if task_id in cycle["path"]]
    dissonance += [
        {
            "id": row["id"],
            "path": row["path"],
            "status": row["status"],
            "reason": row["reason"],
        }
        for row in workspace.get("dissonances", {}).values()
        if task_id in (row.get("path") or [])
    ]
    return {
        "schema": "jethro.navigation.v2",
        "task": {
            "id": task["id"],
            "statement": task["statement"],
            "basis": task["basis"],
            "origin": task["origin"],
        },
        "purpose": purposes,
        "participants": participants,
        "contributions": contributions,
        "related_tasks": related,
        "realising_process": processes[0] if processes else None,
        "realising_processes": processes,
        "dependencies": blocking_dependencies(workspace, task_id),
        "enabling": enabling,
        "pertinence": pertinence,
        "standing": standing_of(workspace, task_id, participant),
        "executions": executions,
        "actionability": explain(workspace, task_id, participant),
        "history": history,
        "historical_outcomes": list((realisation or {}).get("history") or []),
        "succession": {
            "predecessors": predecessors,
            "successors": successors,
            "recurrence": recurrence,
            "reopened": (realisation or {}).get("status") == "under_reconsideration",
        },
        "conditions": conditions,
        "dependency_dissonance": dissonance,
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
