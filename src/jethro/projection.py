"""Purposeful views over the relational workspace.

Membership is computed. It is not a copy of the task. Every item carries the
reasons it appears and the flags that separate an existing task, an inferred
potential, a recommendation and a commitment.
"""

from __future__ import annotations

from typing import Any

from jethro.errors import JethroError
from jethro.contracts import VIEWS


def project(
    workspace: dict[str, Any],
    view: str,
    *,
    participant: str | None = None,
    intent: str | None = None,
    limit: int = 50,
) -> dict[str, Any]:
    if view not in VIEWS:
        raise JethroError("projection.view", f"unknown view {view!r}")
    if limit < 1:
        raise JethroError("projection.limit", "limit must be at least 1")
    if view == "intent" and not intent:
        raise JethroError("projection.intent", "the intent view needs an intent id")
    if view in {"proposed", "undertaken"} and not participant:
        raise JethroError("projection.participant", f"the {view} view needs a participant id")

    if view == "recent":
        items = _recent(workspace, participant, limit)
    else:
        chosen = []
        for task in workspace["tasks"].values():
            reasons = _reasons(workspace, task, view, participant, intent)
            if reasons:
                chosen.append(_item(workspace, task, reasons, participant))
        chosen.sort(key=lambda item: item["task_id"])
        items = chosen[:limit]
    return {
        "schema": "jethro.projection.v1",
        "view": view,
        "participant": participant,
        "intent": intent,
        "items": items,
    }


def explain(workspace: dict[str, Any], task_id: str, participant: str | None = None) -> dict[str, Any]:
    task = workspace["tasks"].get(task_id)
    if task is None:
        raise JethroError("task.missing", f"unknown task {task_id}")
    status = effective_status(workspace, task_id, participant)
    realised = _realised(workspace, task_id)
    undertaken = _party(workspace, task_id, "undertaken_by")
    unmet = [dep for dep in blocking_dependencies(workspace, task_id) if not dep["met"]]
    because: list[str] = []
    actionable = True
    waiting = False
    if status != "pertinent":
        actionable = False
        because.append(f"pertinence is {status or 'unset'}")
    if realised:
        actionable = False
        because.append("the outcome is already recorded as realised")
    if participant:
        if participant not in undertaken:
            actionable = False
            because.append(f"{participant} has not undertaken this task")
    elif not undertaken:
        actionable = False
        because.append("no participant has undertaken this task")
    if unmet:
        actionable = False
        waiting = status == "pertinent" and not realised
        for dep in unmet:
            because.append(_waiting_text(workspace, dep))
    if actionable:
        because.append("pertinent, undertaken, and no blocking dependency is unrealised")
    return {
        "actionable": actionable,
        "waiting": waiting,
        "deferred": status == "deferred",
        "unnecessary": status == "unnecessary",
        "pertinence": status,
        "realised": realised,
        "because": because,
    }


def effective_status(workspace: dict[str, Any], task_id: str, participant: str | None = None) -> str | None:
    rows = [
        row for row in workspace["pertinences"].values()
        if row["active"] and row["task_id"] == task_id
    ]
    if participant:
        specific = [row for row in rows if row["scope"] == participant]
        if specific:
            return specific[-1]["status"]
        shared = [row for row in rows if row["scope"] == "*"]
        return shared[-1]["status"] if shared else None
    statuses = {row["status"] for row in rows}
    for candidate in ("pertinent", "deferred", "potential", "unnecessary"):
        if candidate in statuses:
            return candidate
    return None


def blocking_dependencies(workspace: dict[str, Any], task_id: str) -> list[dict[str, Any]]:
    found = []
    for rel in _active(workspace, source=task_id):
        if rel["kind"] != "depends_on" and not (rel["kind"] == "enables" and rel.get("blocking")):
            continue
        target = rel["target"]
        found.append({
            "relationship_id": rel["id"],
            "kind": rel["kind"],
            "task_id": target,
            "met": _realised(workspace, target),
            "reason": rel["reason"],
        })
    return found


def distinctions(workspace: dict[str, Any], task: dict[str, Any], participant: str | None) -> dict[str, bool]:
    """Keep recommendation and commitment independent.

    For one participant they describe that participant. With no participant,
    a task can be both: one person has undertaken it while another has only
    been recommended it.
    """
    proposed = _party(workspace, task["id"], "proposed_for")
    undertaken = _party(workspace, task["id"], "undertaken_by")
    if participant:
        recommended = participant in proposed and participant not in undertaken
        committed = participant in undertaken
    else:
        recommended = bool(proposed - undertaken)
        committed = bool(undertaken)
    status = effective_status(workspace, task["id"], participant)
    return {
        "existing_task": True,
        "inferred_potential": task["basis"] == "inferred" and status == "potential" and not committed,
        "recommendation": recommended,
        "established_commitment": committed,
    }


def _reasons(workspace, task, view, participant, intent) -> list[dict[str, str]]:
    task_id = task["id"]
    status = effective_status(workspace, task_id, participant)
    if view == "pertinent":
        if status != "pertinent":
            return []
        return [{"code": "pertinent", "text": _pertinence_text(workspace, task_id, participant)}]
    if view == "proposed":
        rel = _one(workspace, "proposed_for", task_id, participant)
        if rel is None:
            return []
        return [{"code": "proposed", "text": rel["reason"]}]
    if view == "undertaken":
        rel = _one(workspace, "undertaken_by", task_id, participant)
        if rel is None:
            return []
        return [{"code": "undertaken", "text": rel["reason"]}]
    if view == "intent":
        rel = _one(workspace, "serves_intent", task_id, intent)
        if rel is None or status != "pertinent":
            return []
        return [{"code": "serves_intent", "text": rel["reason"]}]
    if view == "shared":
        people = sorted(_party(workspace, task_id, "proposed_for") | _party(workspace, task_id, "undertaken_by"))
        if len(people) < 2:
            return []
        return [{"code": "shared_participants", "text": "participants: " + ", ".join(people)}]
    if view == "actionable":
        report = explain(workspace, task_id, participant)
        if not report["actionable"]:
            return []
        return [{"code": "actionable", "text": report["because"][-1]}]
    if view == "waiting":
        report = explain(workspace, task_id, participant)
        if not report["waiting"]:
            return []
        return [{"code": "waiting_on_dependency", "text": text} for text in report["because"] if text.startswith("waiting")]
    if view == "deferred":
        if status != "deferred":
            return []
        return [{"code": "deferred", "text": _pertinence_text(workspace, task_id, participant)}]
    if view == "unnecessary":
        if status != "unnecessary":
            return []
        return [{"code": "unnecessary", "text": _pertinence_text(workspace, task_id, participant)}]
    return []


def _item(workspace, task, reasons, participant) -> dict[str, Any]:
    report = explain(workspace, task["id"], participant)
    return {
        "schema": "jethro.projected-task.v1",
        "task_id": task["id"],
        "statement": task["statement"],
        "basis": task["basis"],
        "reasons": reasons,
        "distinctions": distinctions(workspace, task, participant),
        "actionability": {
            "actionable": report["actionable"],
            "waiting": report["waiting"],
            "deferred": report["deferred"],
            "unnecessary": report["unnecessary"],
            "because": report["because"],
        },
    }


def _recent(workspace, participant, limit) -> list[dict[str, Any]]:
    grouped: dict[str, list[dict[str, str]]] = {}
    order: list[str] = []
    for event in reversed(workspace["events"]):
        task_id = event.get("task_id")
        if not task_id or task_id not in workspace["tasks"]:
            continue
        if participant and not _event_concerns(workspace, event, participant):
            continue
        if task_id not in grouped:
            if len(order) >= limit:
                continue
            grouped[task_id] = []
            order.append(task_id)
        grouped[task_id].append({
            "code": "recently_changed",
            "text": event["reason"],
            "event": event["kind"],
            "at": event["at"],
        })
    items = []
    for task_id in order:
        task = workspace["tasks"][task_id]
        items.append(_item(workspace, task, grouped[task_id], participant))
    return items


def _event_concerns(workspace, event, participant) -> bool:
    after = event.get("after") or {}
    before = event.get("before") or {}
    if after.get("participant_id") == participant or before.get("participant_id") == participant:
        return True
    if after.get("scope") == participant or before.get("scope") == participant:
        return True
    if after.get("target") == participant or before.get("target") == participant:
        return True
    return participant in _party(workspace, event["task_id"], "undertaken_by") or participant in _party(
        workspace, event["task_id"], "proposed_for"
    )


def _pertinence_text(workspace, task_id, participant) -> str:
    rows = [
        row for row in workspace["pertinences"].values()
        if row["active"] and row["task_id"] == task_id
    ]
    if participant:
        specific = [row for row in rows if row["scope"] == participant]
        rows = specific or [row for row in rows if row["scope"] == "*"]
    if not rows:
        return "no pertinence is recorded"
    row = rows[-1]
    return row["because"]


def _waiting_text(workspace, dep) -> str:
    target = dep["task_id"]
    people = sorted(_party(workspace, target, "undertaken_by") | _party(workspace, target, "proposed_for"))
    who = f" ({', '.join(people)})" if people else ""
    statement = workspace["tasks"].get(target, {}).get("statement", target)
    return f"waiting on {target}{who}: {statement}"


def _realised(workspace, task_id) -> bool:
    record = workspace["realisations"].get(task_id)
    return bool(record and record.get("status") == "realised")


def _party(workspace, task_id, kind) -> set[str]:
    return {rel["target"] for rel in _active(workspace, kind=kind, source=task_id)}


def _one(workspace, kind, source, target):
    for rel in _active(workspace, kind=kind, source=source, target=target):
        return rel
    return None


def _active(workspace, *, kind=None, source=None, target=None):
    found = []
    for rel in workspace["relationships"].values():
        if rel["status"] != "active":
            continue
        if kind and rel["kind"] != kind:
            continue
        if source and rel["source"] != source:
            continue
        if target and rel["target"] != target:
            continue
        found.append(rel)
    return found
