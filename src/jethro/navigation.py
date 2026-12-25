"""One task, as a future navigator would need to see it.

The card is a projection of the workspace. It does not invent a second record.
"""

from __future__ import annotations

from typing import Any

from jethro.errors import JethroError
from jethro.projection import (
    _dependencies,
    _Index,
    applies,
    aspects,
    by_intent,
    cooperating,
    explain,
    factors,
    notice,
    outcome_history,
    reconsideration_path,
    reliance_network,
    settled_in,
    standing_of,
    standings,
)
from jethro.refs import described, own_ref, ref_of

HISTORY_LIMIT = 100


def card(
    workspace: dict[str, Any],
    task_id: str,
    *,
    participant: str | None = None,
    intent: str | None = None,
    circumstances: list[str] | None = None,
    history_limit: int | None = HISTORY_LIMIT,
) -> dict[str, Any]:
    """One task in one context.

    ``history`` and ``historical_outcomes`` hold the latest entries, oldest
    first. The totals say how many there are, and ``Engine.history`` pages them.
    """
    if history_limit is not None and history_limit < 1:
        raise JethroError("history.page", "history_limit must be at least 1")
    context = {"participant": participant, "intent": intent, "circumstances": circumstances}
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
    references = []
    for rel in rels:
        other = rel["target"] if rel["source"] == task_id else rel["source"]
        direction = "out" if rel["source"] == task_id else "in"
        if rel["kind"] == "serves_intent" and direction == "out":
            served = workspace["intents"].get(other)
            if served:
                purposes.append({"intent_id": other, "statement": served["statement"], "reason": rel["reason"]})
        elif rel["kind"] == "contributes_to_outcome" and direction == "out":
            outcome = workspace["outcomes"].get(other)
            if outcome:
                purposes.append({"outcome_id": other, "statement": outcome["statement"], "reason": rel["reason"]})
        elif rel["kind"] == "arises_from" and direction == "out":
            circumstance = workspace["circumstances"].get(other)
            if circumstance:
                arose.append({"circumstance_id": other, "statement": circumstance["statement"], "reason": rel["reason"]})
            else:
                references.append(_reference(workspace, rel))
        elif rel["kind"] in {"rests_on", "about"} and direction == "out":
            references.append(_reference(workspace, rel))
        elif rel["kind"] in {"proposed_for", "undertaken_by"} and direction == "out":
            person = workspace["participants"].get(other)
            participants.append({
                "participant_id": other,
                "name": None if person is None else person["name"],
                "kind": None if person is None else person["kind"],
                "role": "undertaken" if rel["kind"] == "undertaken_by" else "proposed",
                "proposed_by": (rel.get("detail") or {}).get("proposed_by"),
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
            "joins": row.get("joins"),
            "with": _with(workspace, row),
            "because": row.get("because"),
            "began_at": row.get("began_at"),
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
    index = _Index(workspace)
    dissonance = [cycle for cycle in index.cycles if task_id in cycle["path"]]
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
    outcomes = outcome_history(workspace, task_id)
    standing = standing_of(workspace, task_id, **context, index=index)
    latest = -history_limit if history_limit else 0
    seen = (participant, intent, circumstances)
    report = explain(workspace, task_id, *seen, index=index)
    return {
        "schema": "jethro.navigation.v2",
        "task": {
            "id": task["id"],
            "ref": own_ref(workspace, "task", task["id"]),
            "revision": task["revision"],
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
        "dependencies": _dependencies(workspace, task_id, index, **context),
        "enabling": enabling,
        "pertinence": pertinence,
        "standing": standing,
        "executions": executions,
        "actionability": report,
        "aspects": aspects(workspace, task_id, *seen, index, report, standing),
        "by_intent": by_intent(workspace, task_id, participant, circumstances, index),
        "factors": factors(workspace, task_id, *seen, index, report, standing),
        "references": references,
        "sufficiency": [
            {key: row[key] for key in
             ("id", "scope", "context", "status", "because", "at", "evidence_id", "holds_everywhere_because")}
            for row in standings(workspace, task_id) if row["realised_count"]
        ],
        "history": history[latest:],
        "history_total": len(history),
        "historical_outcomes": outcomes[latest:],
        "historical_outcomes_total": len(outcomes),
        "realisation": None if realisation is None else dict(realisation),
        "reconsiderations": [
            {
                **notice(workspace, note, index.grounds),
                **reconsideration_path(workspace, note),
                "applies": applies(note["context"], **context)
                and not settled_in(workspace, note, *seen, index),
            }
            for note in workspace["reconsiderations"].values()
            if note["task_id"] == task_id and note["status"] == "pertinent"
        ],
        "affects": [
            {"task_id": step["task_id"], "depth": step["depth"], "reached_from": step["reached_from"]}
            for step in reliance_network(workspace, task_id)[1:]
        ],
        "succession": {
            "predecessors": predecessors,
            "successors": successors,
            "recurrence": recurrence,
            "reopened": standing["outcome"] == "under_reconsideration",
        },
        "conditions": conditions,
        "dependency_dissonance": dissonance,
        "evidence": evidence,
        "arose_from": arose,
    }


def explanation(
    workspace: dict[str, Any],
    task_id: str,
    *,
    participant: str | None = None,
    intent: str | None = None,
    circumstances: list[str] | None = None,
) -> dict[str, Any]:
    """Answers to the questions a participant asks about a task, from recorded facts.

    An empty answer means nothing is recorded. It is not filled in.
    """
    seen = card(
        workspace, task_id, participant=participant, intent=intent, circumstances=circumstances, history_limit=10,
    )
    context = {"participant": participant, "intent": intent, "circumstances": circumstances}
    detail = seen["actionability"]["pertinence_detail"]
    task = seen["task"]
    intents = []
    for purpose in seen["purpose"]:
        intent_id = purpose.get("intent_id") or workspace["outcomes"][purpose["outcome_id"]].get("intent_id")
        served = workspace["intents"].get(intent_id) or {}
        intents.append({**purpose, "intent_id": intent_id, "holder": served.get("holder")})
    waiting = [dep for dep in seen["dependencies"] if not dep["met"]]
    return {
        "schema": "jethro.explanation.v1",
        "task_id": task_id,
        "ref": task["ref"],
        "statement": task["statement"],
        "context": {**context, "circumstances": list(circumstances or [])},
        "why_it_exists": {
            "basis": task["basis"],
            "origin": task["origin"],
            "projected_by": task["origin"].get("projected_by"),
            "arose_from": seen["arose_from"],
            "predecessors": seen["succession"]["predecessors"],
            "recurrence": seen["succession"]["recurrence"],
        },
        "whose_intent": intents,
        "why_pertinent_now": {
            "status": detail["status"], "because": detail["because"], "assessments": detail["assessments"],
        },
        "for_each_intent": seen["by_intent"],
        "relative_priority": seen["factors"],
        "rests_on": [row for row in seen["references"] if row["relationship"] == "rests_on"],
        "to_whom": [
            {"scope": row["scope"], "context": row["context"], "status": row["status"], "because": row["because"]}
            for row in seen["pertinence"]
        ],
        # A recommendation is somebody's suggestion. Only an undertaking is that participant's commitment.
        "undertaken_by": [row for row in seen["participants"] if row["role"] == "undertaken"],
        "recommended_to": [row for row in seen["participants"] if row["role"] == "proposed"],
        "happening_now": {
            "standing": seen["standing"]["labels"],
            "executions": [row for row in seen["executions"] if row["status"] in {"in_progress", "paused"}],
        },
        "preventing_progress": {
            "actionable": seen["actionability"]["actionable"],
            "because": [] if seen["actionability"]["actionable"] else seen["actionability"]["because"],
            "waiting_on": waiting,
            "dissonance": seen["actionability"]["dependency_dissonance"],
        },
        "realisation": {
            "standing": seen["standing"]["outcome"],
            "sufficient_for": [row for row in seen["sufficiency"] if row["status"] == "realised"],
            "evidence": [row for row in seen["evidence"] if row["establishes_outcome"]],
            "other_evidence": [row for row in seen["evidence"] if not row["establishes_outcome"]],
        },
        "what_changed": [
            {"at": event["at"], "kind": event["kind"], "reason": event["reason"], "event_id": event["id"]}
            for event in seen["history"]
        ],
        "being_reconsidered": [note for note in seen["reconsiderations"] if note["applies"]],
        "may_affect": seen["affects"],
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


def _reference(workspace: dict, rel: dict) -> dict:
    """Something another component owns. ``changed_since`` is its revision now, if that is not the one relied on.

    When the order of its revisions is not known, ``changed_since`` is the one
    reported last, and ``order_known`` says that it may not be the current one.
    """
    held, detail = workspace["references"][rel["target"]], rel.get("detail") or {}
    relied_on = detail.get("revision")
    return {
        **described(held),
        "ref": str(ref_of(held, relied_on)),
        "relationship": rel["kind"],
        "revision": relied_on,
        "changed_since": held["revision"] if held["revision"] != relied_on else None,
        "aspects": list(detail.get("aspects") or []),
        "within": detail.get("within"),
        "reason": rel["reason"],
    }


def _with(workspace: dict, row: dict) -> list[str]:
    """The executions this one cooperates with. Empty means it is independent."""
    return sorted(cooperating(workspace, row) - {row["id"]})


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
        "reported_by": body.get("reported_by"),
        "execution_ids": list(body.get("execution_ids") or []),
        "evidence": list(body.get("evidence") or []),
        "reason": rel["reason"],
    }
