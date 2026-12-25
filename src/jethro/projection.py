"""Purposeful views over the relational workspace.

Membership is computed. It is not a copy of the task. Pertinence is resolved
for the context being asked about. An assessment made for one intent or one
participant does not answer a question about another.

Pertinence, commitment, execution and outcome standing stay separate. A view
may show more than one of them at once.
"""

from __future__ import annotations

from collections import defaultdict, deque
from typing import Any

from jethro.errors import JethroError
from jethro.contracts import VIEWS


def project(
    workspace: dict[str, Any],
    view: str,
    *,
    participant: str | None = None,
    intent: str | None = None,
    circumstances: list[str] | None = None,
    limit: int = 50,
) -> dict[str, Any]:
    if view not in VIEWS:
        raise JethroError("projection.view", f"unknown view {view!r}")
    if limit < 1:
        raise JethroError("projection.limit", "limit must be at least 1")
    if view == "intent" and not intent:
        raise JethroError("projection.intent", "the intent view needs an intent id")
    if view in {"proposed", "undertaken", "attention"} and not participant:
        raise JethroError("projection.participant", f"the {view} view needs a participant id")

    if view == "recent":
        items = _recent(workspace, participant, intent, circumstances, limit)
    else:
        index = _Index(workspace)
        chosen = []
        for task in workspace["tasks"].values():
            reasons = _reasons(workspace, task, view, participant, intent, circumstances, index)
            if reasons:
                chosen.append(_item(workspace, task, reasons, participant, intent, circumstances, index))
        chosen.sort(key=lambda item: item["task_id"])
        items = chosen[:limit]
    return {
        "schema": "jethro.projection.v2",
        "view": view,
        "participant": participant,
        "intent": intent,
        "circumstances": list(circumstances or []),
        "items": items,
    }


def explain(
    workspace: dict[str, Any],
    task_id: str,
    participant: str | None = None,
    intent: str | None = None,
    circumstances: list[str] | None = None,
    index: "_Index | None" = None,
) -> dict[str, Any]:
    task = workspace["tasks"].get(task_id)
    if task is None:
        raise JethroError("task.missing", f"unknown task {task_id}")
    status, pertinence = resolve_pertinence(
        workspace, task_id, participant, intent, circumstances, index=index,
    )
    outcome = outcome_standing(
        workspace, task_id, participant=participant, intent=intent, circumstances=circumstances, index=index,
    )
    realised = outcome == "realised"
    undertaken = _party(workspace, task_id, "undertaken_by", index)
    unmet = [
        dep for dep in _dependencies(
            workspace, task_id, index, participant=participant, intent=intent, circumstances=circumstances,
        )
        if not dep["met"]
    ]
    cycle_source = index.cycles if index is not None else blocking_cycles(workspace)
    cycles = [cycle for cycle in cycle_source if task_id in cycle["path"]]
    because: list[str] = []
    actionable = True
    waiting = False
    if pertinence["unresolved"]:
        actionable = False
        because.append("pertinence assessments in this context disagree")
    elif status != "pertinent":
        actionable = False
        because.append(f"pertinence is {status or 'unset'}")
    if outcome == "realised":
        actionable = False
        because.append("the current outcome standing is realised")
    elif outcome == "superseded":
        actionable = False
        because.append("the task has been superseded")
    elif outcome == "under_reconsideration":
        notices = open_notices(workspace, task_id, participant, intent, circumstances, index)
        because.extend(reconsideration_text(workspace, note) for note in notices)
        if not notices:
            because.append("a previous realisation is being reconsidered")
    if participant:
        if participant not in undertaken:
            actionable = False
            because.append(f"{participant} has not undertaken this task")
    elif not undertaken:
        actionable = False
        because.append("no participant has undertaken this task")
    if cycles:
        actionable = False
        waiting = False
        for cycle in cycles:
            because.append("blocking cycle: " + " -> ".join(cycle["path"]))
    elif unmet:
        actionable = False
        waiting = status == "pertinent" and outcome not in {"realised", "superseded"}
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
        "pertinence_detail": pertinence,
        "realised": realised,
        "outcome": outcome,
        "dependency_dissonance": cycles,
        "because": because,
    }


def resolve_pertinence(
    workspace: dict[str, Any],
    task_id: str,
    participant: str | None = None,
    intent: str | None = None,
    circumstances: list[str] | None = None,
    index: "_Index | None" = None,
) -> tuple[str | None, dict[str, Any]]:
    """The assessments that answer this context, most specific first.

    An assessment constrained to a different participant, intent or set of
    circumstances does not apply. Equally specific assessments that disagree
    stay unresolved rather than preferring pertinent.
    """
    if index is not None:
        rows = index.pertinences.get(task_id, [])
    else:
        rows = [
            row for row in workspace["pertinences"].values()
            if row["active"] and row["task_id"] == task_id
        ]
    applicable = []
    for row in rows:
        context = _context_of(row, workspace)
        if applies(context, participant, intent, circumstances):
            applicable.append((_specificity(context), row, context))
    if not applicable:
        return None, {
            "status": None,
            "assessments": [],
            "unresolved": False,
            "because": "no pertinence is recorded",
        }
    best = max(item[0] for item in applicable)
    chosen = [item for item in applicable if item[0] == best]
    statuses = {row["status"] for _, row, _ in chosen}
    unresolved = len(statuses) > 1
    status = None if unresolved else next(iter(statuses))
    assessments = []
    for _, row, context in sorted(chosen, key=lambda item: item[1]["id"]):
        assessments.append({
            "id": row["id"],
            "scope": row["scope"],
            "status": row["status"],
            "because": row["because"],
            "basis": row["basis"],
            "context": context,
            "respects": dict(row.get("respects") or {}),
            "degree": row.get("degree"),
            "evidence": list(row.get("evidence") or []),
        })
    because = "assessments disagree" if unresolved else assessments[-1]["because"]
    return status, {
        "status": status,
        "assessments": assessments,
        "unresolved": unresolved,
        "because": because,
    }


def effective_status(
    workspace: dict[str, Any],
    task_id: str,
    participant: str | None = None,
    intent: str | None = None,
    circumstances: list[str] | None = None,
    index: "_Index | None" = None,
) -> str | None:
    status, _detail = resolve_pertinence(
        workspace, task_id, participant, intent, circumstances, index=index,
    )
    return status


def outcome_standing(
    workspace: dict[str, Any],
    task_id: str,
    *,
    participant: str | None = None,
    intent: str | None = None,
    circumstances: list[str] | None = None,
    index: "_Index | None" = None,
) -> str:
    """The standing in one context. A notice for another context does not change it."""
    base = (workspace["realisations"].get(task_id) or {}).get("status") or "open"
    if base != "realised":
        return base
    if open_notices(workspace, task_id, participant, intent, circumstances, index):
        return "under_reconsideration"
    return base


def open_notices(
    workspace, task_id, participant=None, intent=None, circumstances=None, index: "_Index | None" = None,
) -> list[dict[str, Any]]:
    """Reconsiderations of this task that are pertinent in this context."""
    rows = index.notices.get(task_id, ()) if index is not None else (
        note for note in workspace["reconsiderations"].values()
        if note["task_id"] == task_id and note["status"] == "pertinent"
    )
    return [note for note in rows if applies(note["context"], participant, intent, circumstances)]


def outcome_history(workspace: dict[str, Any], task_id: str) -> list[dict[str, Any]]:
    """Every change of outcome standing, oldest first, from the records that hold it."""
    row = workspace["realisations"].get(task_id)
    if row is None:
        return []
    found = []
    for archive in workspace["archives"].values():
        if archive["record_id"] == row["id"]:
            old = archive["record"]
            # 0.1 kept only the standing itself.
            found.extend(dict(entry) for entry in old.get("history") or [
                {key: old[key] for key in ("status", "because", "at", "evidence_ids") if key in old}
            ])
    for event in workspace["events"]:
        after = event.get("after") or {}
        if event["kind"].startswith("outcome_") and after.get("id") == row["id"]:
            found.append({
                "status": after.get("status"),
                "because": event["reason"],
                "at": event["at"],
                "event_id": event["id"],
                "evidence_id": after.get("evidence_id"),
                **({"scope": after["scope"]} if after.get("scope") else {}),
            })
    return found


def evidence_ids(workspace: dict[str, Any], task_id: str) -> list[str]:
    """Results recorded as establishing this task's outcome, oldest first."""
    found = []
    for archive in workspace["archives"].values():
        if archive["task_id"] == task_id and archive["collection"] == "realisations":
            found.extend(archive["record"].get("evidence_ids") or [])
    found.extend(row["id"] for row in workspace["results"].values() if row["task_id"] == task_id)
    return list(dict.fromkeys(found))


def reliance_network(workspace: dict[str, Any], origin: str, *, stop=frozenset()) -> list[dict[str, Any]]:
    """The origin, then every task whose outcome relies on it, nearest first.

    Each task appears once, with its ``depth``, the task before it on one
    shortest path, and every task through which it was reached. A relationship
    that only orders the work is not followed.
    Tasks in ``stop`` are neither listed nor followed.
    """
    if origin in stop:
        return []
    dependents: dict[str, list[tuple[str, str]]] = defaultdict(list)
    for dependent, prerequisite, rel in blocking_edges(workspace):
        if (rel.get("detail") or {}).get("reliance") != "order_only":
            dependents[prerequisite].append((dependent, rel["id"]))
    steps = {origin: {
        "task_id": origin, "before": None, "relationship_id": None, "depth": 0, "reached_from": [],
    }}
    queue = deque([origin])
    while queue:
        current = steps[queue.popleft()]
        for dependent, relationship_id in dependents.get(current["task_id"], ()):
            if dependent in stop or dependent == origin:
                continue
            step = steps.get(dependent)
            if step is None:
                step = steps[dependent] = {
                    "task_id": dependent,
                    "before": current["task_id"],
                    "relationship_id": relationship_id,
                    "depth": current["depth"] + 1,
                    "reached_from": [],
                }
                queue.append(dependent)
            if current["task_id"] not in step["reached_from"]:
                step["reached_from"].append(current["task_id"])
    return list(steps.values())


def reconsideration_path(workspace: dict[str, Any], note: dict[str, Any]) -> dict[str, list[str]]:
    """The whole path from the origin to this notice.

    A notice holds only the part after the notice before it. Holding the whole
    path in each would make a deep chain cost the square of its depth.
    """
    tasks, relationships = list(reversed(note["via"])), list(reversed(note["via_relationship_ids"]))
    while note["after_notice_id"]:
        note = workspace["reconsiderations"][note["after_notice_id"]]
        tasks.extend(reversed(note["via"][:-1]))
        relationships.extend(reversed(note["via_relationship_ids"]))
    return {"path": tasks[::-1], "relationship_ids": relationships[::-1]}


def cycle_through(workspace: dict[str, Any], relationship: dict[str, Any]) -> dict[str, Any] | None:
    """A shortest blocking cycle that uses this relationship, if it closes one."""
    prerequisites: dict[str, list[tuple[str, str]]] = defaultdict(list)
    ends = None
    for dependent, prerequisite, rel in blocking_edges(workspace):
        prerequisites[dependent].append((prerequisite, rel["id"]))
        if rel["id"] == relationship["id"]:
            ends = (dependent, prerequisite)
    if ends is None:
        return None
    start, first = ends
    came: dict[str, tuple[str, str]] = {first: (start, relationship["id"])}
    queue = deque([first])
    while queue:
        node = queue.popleft()
        if node == start:
            break
        for nxt, relationship_id in prerequisites.get(node, ()):
            if nxt not in came:
                came[nxt] = (node, relationship_id)
                queue.append(nxt)
    if start not in came:
        return None
    body, ids, node = [], [], start
    while True:
        node, relationship_id = came[node]
        body.append(node)
        ids.append(relationship_id)
        if node == start:
            break
    body.reverse()
    ids.reverse()
    turn = body.index(min(body))
    body, ids = body[turn:] + body[:turn], ids[turn:] + ids[:turn]
    return {"path": [*body, body[0]], "relationship_ids": ids}


def established_outcome(
    workspace: dict[str, Any],
    task_id: str,
    *,
    participant: str | None = None,
    intent: str | None = None,
    circumstances: list[str] | None = None,
    index: "_Index | None" = None,
) -> bool:
    """True only while the current standing is realised in this context.

    A historical realisation that is under reconsideration does not satisfy
    a blocking dependency. A notice for another context does not change this one.
    """
    return outcome_standing(
        workspace, task_id, participant=participant, intent=intent, circumstances=circumstances, index=index,
    ) == "realised"


def blocking_dependencies(
    workspace: dict[str, Any],
    task_id: str,
    *,
    participant: str | None = None,
    intent: str | None = None,
    circumstances: list[str] | None = None,
) -> list[dict[str, Any]]:
    """Prerequisites of this task.

    ``depends_on`` points from the dependent task to its prerequisite.
    A blocking ``enables`` points from the prerequisite to the task it enables,
    which is the inverse direction and the same blocking effect.
    """
    return _dependencies(
        workspace, task_id, None,
        participant=participant, intent=intent, circumstances=circumstances,
    )


def _dependencies(
    workspace: dict[str, Any],
    task_id: str,
    index: "_Index | None",
    *,
    participant: str | None = None,
    intent: str | None = None,
    circumstances: list[str] | None = None,
) -> list[dict[str, Any]]:
    if index is not None:
        found = []
        for prerequisite, rel in index.deps.get(task_id, []):
            found.append({
                "relationship_id": rel["id"],
                "kind": rel["kind"],
                "task_id": prerequisite,
                "met": established_outcome(
                    workspace, prerequisite,
                    participant=participant, intent=intent, circumstances=circumstances, index=index,
                ),
                "reason": rel["reason"],
            })
        return found
    found = []
    for rel in _active(workspace):
        if rel["kind"] == "depends_on" and rel["source"] == task_id and _blocks(rel):
            prerequisite = rel["target"]
        elif rel["kind"] == "enables" and rel["target"] == task_id and _blocks(rel):
            prerequisite = rel["source"]
        else:
            continue
        found.append({
            "relationship_id": rel["id"],
            "kind": rel["kind"],
            "task_id": prerequisite,
            "met": established_outcome(
                workspace, prerequisite,
                participant=participant, intent=intent, circumstances=circumstances,
            ),
            "reason": rel["reason"],
        })
    return found


def blocking_edges(workspace: dict[str, Any]) -> list[tuple[str, str, dict[str, Any]]]:
    """Active blocking edges as (dependent, prerequisite, relationship)."""
    edges = []
    for rel in _active(workspace):
        if rel["kind"] == "depends_on" and _blocks(rel):
            edges.append((rel["source"], rel["target"], rel))
        elif rel["kind"] == "enables" and _blocks(rel):
            edges.append((rel["target"], rel["source"], rel))
    return edges


def blocking_cycles(workspace: dict[str, Any]) -> list[dict[str, Any]]:
    """Cycles of simultaneously active blocking edges.

    Iterative structure, non-blocking enablement and inactive conditional
    edges are not edges of this graph, so they are not reported as deadlocks.
    """
    graph: dict[str, list[str]] = {}
    relationship_ids: dict[tuple[str, str], str] = {}
    for dependent, prerequisite, rel in blocking_edges(workspace):
        graph.setdefault(dependent, []).append(prerequisite)
        relationship_ids[(dependent, prerequisite)] = rel["id"]
    return _cycles_from(graph, relationship_ids)


def _cycles_from(graph: dict[str, list[str]], relationship_ids: dict[tuple[str, str], str]) -> list[dict[str, Any]]:
    cycles: list[list[str]] = []
    done: set[str] = set()
    for root in list(graph):
        if root in done:
            continue
        # An explicit stack: a dependency chain can be longer than Python's recursion limit.
        path, position = [root], {root: 0}
        pending = [iter(graph.get(root, ()))]
        while pending:
            nxt = next(pending[-1], None)
            if nxt is None:
                pending.pop()
                node = path.pop()
                del position[node]
                done.add(node)
            elif nxt in position:
                cycles.append(path[position[nxt]:] + [nxt])
            elif nxt not in done:
                position[nxt] = len(path)
                path.append(nxt)
                pending.append(iter(graph.get(nxt, ())))
    unique = []
    seen: set[tuple[str, ...]] = set()
    for path in cycles:
        body = path[:-1]
        if not body:
            continue
        start = min(range(len(body)), key=lambda index: body[index])
        canon = tuple(body[start:] + body[:start])
        if canon in seen:
            continue
        seen.add(canon)
        ids = []
        paired = list(canon) + [canon[0]]
        for left, right in zip(paired, paired[1:]):
            ids.append(relationship_ids.get((left, right)))
        unique.append({
            "path": list(canon) + [canon[0]],
            "relationship_ids": ids,
            "reason": "these blocking relationships are active together",
        })
    return unique


def standing_of(
    workspace: dict[str, Any],
    task_id: str,
    participant: str | None = None,
    intent: str | None = None,
    circumstances: list[str] | None = None,
    index: "_Index | None" = None,
    report: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Several aspects at once. This is not a single state machine."""
    status, pertinence = resolve_pertinence(
        workspace, task_id, participant, intent, circumstances, index=index,
    )
    outcome = outcome_standing(
        workspace, task_id, participant=participant, intent=intent, circumstances=circumstances, index=index,
    )
    proposed = _party(workspace, task_id, "proposed_for", index)
    undertaken = _party(workspace, task_id, "undertaken_by", index)
    if index is not None:
        executions = list(index.executions.get(task_id, []))
    else:
        executions = [
            row for row in workspace["executions"].values()
            if row["task_id"] == task_id and row.get("status") != "finished"
        ]
    if participant:
        executions = [row for row in executions if row["participant_id"] == participant]
        recommended = participant in proposed and participant not in undertaken
        committed = participant in undertaken
    else:
        recommended = bool(proposed - undertaken)
        committed = bool(undertaken)
    if report is None:
        report = explain(workspace, task_id, participant, intent, circumstances, index=index)
    current = executions[-1]["status"] if executions else None
    labels: list[str] = []
    if status == "potential":
        labels.append("potentially pertinent")
    if status == "pertinent":
        labels.append("pertinent")
    if status == "unnecessary":
        labels.append("unnecessary")
    if status == "deferred":
        labels.append("deferred")
    if recommended:
        labels.append("recommended")
    if committed:
        labels.append("undertaken")
    if len(undertaken) >= 2:
        labels.append("shared commitment")
    if current == "in_progress":
        labels.append("currently in progress")
    if current == "paused":
        labels.append("paused")
    if report["waiting"]:
        labels.append("waiting on dependency")
    if outcome == "under_reconsideration":
        labels.append("subject to reconsideration")
    if outcome == "realised":
        labels.append("realised")
    if outcome == "superseded":
        labels.append("superseded")
    if report["dependency_dissonance"]:
        labels.append("dependency dissonance")
    ready = (
        committed
        and status == "pertinent"
        and outcome in {"open", "under_reconsideration"}
        and current is None
        and not report["waiting"]
        and not report["dependency_dissonance"]
        and not pertinence["unresolved"]
    )
    if ready:
        labels.append("ready to begin")
    attention = _attention(labels)
    commitment = "none"
    if committed and len(undertaken) >= 2 and not participant:
        commitment = "shared"
    elif committed:
        commitment = "undertaken"
    elif recommended:
        commitment = "recommended"
    execution = current or ("ready" if ready else "not_started")
    return {
        "pertinence": status,
        "commitment": commitment,
        "execution": execution,
        "outcome": outcome,
        "labels": labels,
        "attention": attention,
        "respects": _respects(pertinence),
        "degree": _degree(pertinence),
    }


def distinctions(
    workspace: dict[str, Any],
    task: dict[str, Any],
    participant: str | None,
    index: "_Index | None" = None,
    *,
    intent: str | None = None,
    circumstances: list[str] | None = None,
) -> dict[str, bool]:
    """Keep recommendation and commitment independent.

    For one participant they describe that participant. With no participant,
    a task can be both: one person has undertaken it while another has only
    been recommended it.
    """
    proposed = _party(workspace, task["id"], "proposed_for", index)
    undertaken = _party(workspace, task["id"], "undertaken_by", index)
    if participant:
        recommended = participant in proposed and participant not in undertaken
        committed = participant in undertaken
    else:
        recommended = bool(proposed - undertaken)
        committed = bool(undertaken)
    status = effective_status(workspace, task["id"], participant, intent, circumstances, index=index)
    return {
        "existing_task": True,
        "inferred_potential": task["basis"] == "inferred" and status == "potential" and not committed,
        "recommendation": recommended,
        "established_commitment": committed,
    }


def _reasons(workspace, task, view, participant, intent, circumstances, index: "_Index") -> list[dict[str, str]]:
    task_id = task["id"]
    status = effective_status(workspace, task_id, participant, intent, circumstances, index=index)
    if view == "pertinent":
        if status != "pertinent":
            return []
        return [{"code": "pertinent", "text": _pertinence_text(workspace, task_id, participant, intent, circumstances, index)}]
    if view == "proposed":
        rel = _one(workspace, "proposed_for", task_id, participant, index)
        if rel is None:
            return []
        return [{"code": "proposed", "text": rel["reason"]}]
    if view == "undertaken":
        rel = _one(workspace, "undertaken_by", task_id, participant, index)
        if rel is None:
            return []
        return [{"code": "undertaken", "text": rel["reason"]}]
    if view == "intent":
        rel = _one(workspace, "serves_intent", task_id, intent, index)
        if rel is None or status != "pertinent":
            return []
        return [{"code": "serves_intent", "text": rel["reason"]}]
    if view == "shared":
        people = sorted(_party(workspace, task_id, "undertaken_by", index))
        if len(people) < 2:
            return []
        return [{"code": "shared_commitment", "text": "undertaken by: " + ", ".join(people)}]
    if view == "involved":
        people = sorted(
            _party(workspace, task_id, "proposed_for", index) | _party(workspace, task_id, "undertaken_by", index)
        )
        if len(people) < 2:
            return []
        return [{"code": "involved_participants", "text": "participants: " + ", ".join(people)}]
    if view == "actionable":
        report = explain(workspace, task_id, participant, intent, circumstances, index=index)
        if not report["actionable"]:
            return []
        return [{"code": "actionable", "text": report["because"][-1]}]
    if view == "waiting":
        report = explain(workspace, task_id, participant, intent, circumstances, index=index)
        if not report["waiting"]:
            return []
        return [{"code": "waiting_on_dependency", "text": text} for text in report["because"] if text.startswith("waiting")]
    if view == "deferred":
        if status != "deferred":
            return []
        return [{"code": "deferred", "text": _pertinence_text(workspace, task_id, participant, intent, circumstances, index)}]
    if view == "unnecessary":
        if status != "unnecessary":
            return []
        return [{"code": "unnecessary", "text": _pertinence_text(workspace, task_id, participant, intent, circumstances, index)}]
    if view == "attention":
        standing = standing_of(workspace, task_id, participant, intent, circumstances, index=index)
        if not standing["attention"]:
            return []
        return [{"code": "attention", "text": ", ".join(standing["labels"])}]
    if view == "ready":
        standing = standing_of(workspace, task_id, participant, intent, circumstances, index=index)
        if "ready to begin" not in standing["labels"]:
            return []
        return [{"code": "ready", "text": "undertaken, pertinent, and not waiting"}]
    if view == "in_progress":
        standing = standing_of(workspace, task_id, participant, intent, circumstances, index=index)
        if "currently in progress" not in standing["labels"]:
            return []
        return [{"code": "in_progress", "text": "work is in progress"}]
    if view == "reconsideration":
        if outcome_standing(
            workspace, task_id, participant=participant, intent=intent, circumstances=circumstances, index=index,
        ) != "under_reconsideration":
            return []
        notices = open_notices(workspace, task_id, participant, intent, circumstances, index)
        return [{"code": "reconsideration", "text": reconsideration_text(workspace, note)} for note in notices] or [
            {"code": "reconsideration", "text": "a previous realisation is being reconsidered"}
        ]
    if view == "superseded":
        if outcome_standing(workspace, task_id) != "superseded":
            return []
        return [{"code": "superseded", "text": "a successor or an explicit supersession replaced this task"}]
    return []


def _item(workspace, task, reasons, participant, intent, circumstances, index: "_Index | None" = None) -> dict[str, Any]:
    report = explain(workspace, task["id"], participant, intent, circumstances, index=index)
    standing = standing_of(
        workspace, task["id"], participant, intent, circumstances, index=index, report=report,
    )
    return {
        "schema": "jethro.projected-task.v2",
        "task_id": task["id"],
        "statement": task["statement"],
        "basis": task["basis"],
        "reasons": reasons,
        "distinctions": distinctions(
            workspace, task, participant, index, intent=intent, circumstances=circumstances,
        ),
        "standing": standing,
        "actionability": {
            "actionable": report["actionable"],
            "waiting": report["waiting"],
            "deferred": report["deferred"],
            "unnecessary": report["unnecessary"],
            "because": report["because"],
        },
    }


def _recent(workspace, participant, intent, circumstances, limit) -> list[dict[str, Any]]:
    index = _Index(workspace)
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
        items.append(_item(workspace, task, grouped[task_id], participant, intent, circumstances, index))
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


def _pertinence_text(workspace, task_id, participant, intent, circumstances, index: "_Index | None" = None) -> str:
    _status, detail = resolve_pertinence(
        workspace, task_id, participant, intent, circumstances, index=index,
    )
    return detail["because"]


def reconsideration_text(workspace: dict[str, Any], note: dict[str, Any]) -> str:
    if note["task_id"] == note["origin_task_id"]:
        return f"a previous realisation is being reconsidered: {note['because']}"
    path = reconsideration_path(workspace, note)["path"]
    if len(path) > 8:
        path = [*path[:3], f"({len(path) - 6} more)", *path[-3:]]
    return (
        f"a previous realisation relies on {note['origin_task_id']}, which is being reconsidered: "
        f"{note['because']} (through {' -> '.join(path)})"
    )


def _waiting_text(workspace, dep) -> str:
    target = dep["task_id"]
    people = sorted(_party(workspace, target, "undertaken_by") | _party(workspace, target, "proposed_for"))
    who = f" ({', '.join(people)})" if people else ""
    statement = workspace["tasks"].get(target, {}).get("statement", target)
    return f"waiting on {target}{who}: {statement}"


def _party(workspace, task_id, kind, index: "_Index | None" = None) -> set[str]:
    if index is not None:
        return {rel["target"] for rel in index.by_source.get((kind, task_id), ())}
    return {rel["target"] for rel in _active(workspace, kind=kind, source=task_id)}


def _one(workspace, kind, source, target, index: "_Index | None" = None):
    if index is not None:
        for rel in index.by_source.get((kind, source), ()):
            if rel["target"] == target:
                return rel
        return None
    for rel in _active(workspace, kind=kind, source=source, target=target):
        return rel
    return None


class _Index:
    """Facts grouped once so a view does not rescan the workspace per task."""

    def __init__(self, workspace: dict[str, Any]):
        self.pertinences: dict[str, list] = defaultdict(list)
        for row in workspace["pertinences"].values():
            if row["active"]:
                self.pertinences[row["task_id"]].append(row)
        self.by_source: dict[tuple[str, str], list] = defaultdict(list)
        self.deps: dict[str, list[tuple[str, dict]]] = defaultdict(list)
        graph: dict[str, list[str]] = {}
        relationship_ids: dict[tuple[str, str], str] = {}
        for rel in workspace["relationships"].values():
            if rel["status"] != "active":
                continue
            self.by_source[(rel["kind"], rel["source"])].append(rel)
            if rel["kind"] == "depends_on" and _blocks(rel):
                self.deps[rel["source"]].append((rel["target"], rel))
                graph.setdefault(rel["source"], []).append(rel["target"])
                relationship_ids[(rel["source"], rel["target"])] = rel["id"]
            elif rel["kind"] == "enables" and _blocks(rel):
                self.deps[rel["target"]].append((rel["source"], rel))
                graph.setdefault(rel["target"], []).append(rel["source"])
                relationship_ids[(rel["target"], rel["source"])] = rel["id"]
        self.cycles = _cycles_from(graph, relationship_ids)
        self.notices: dict[str, list] = defaultdict(list)
        for note in workspace["reconsiderations"].values():
            if note["status"] == "pertinent":
                self.notices[note["task_id"]].append(note)
        self.executions: dict[str, list] = defaultdict(list)
        for row in workspace["executions"].values():
            if row.get("status") != "finished":
                self.executions[row["task_id"]].append(row)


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


def _blocks(rel: dict[str, Any]) -> bool:
    if not rel.get("blocking"):
        return False
    detail = rel.get("detail") or {}
    if detail.get("active") is False:
        return False
    return True


def _context_of(row: dict[str, Any], workspace: dict[str, Any]) -> dict[str, Any]:
    if row.get("context"):
        context = row["context"]
        return {
            "participant": context.get("participant"),
            "intent": context.get("intent"),
            "circumstances": list(context.get("circumstances") or []),
        }
    scope = row.get("scope") or "*"
    if scope == "*":
        return {"participant": None, "intent": None, "circumstances": []}
    if scope in workspace.get("participants", {}):
        return {"participant": scope, "intent": None, "circumstances": []}
    if scope in workspace.get("intents", {}):
        return {"participant": None, "intent": scope, "circumstances": []}
    return {"participant": None, "intent": None, "circumstances": []}


def is_unconstrained(context: dict[str, Any]) -> bool:
    return not (context["participant"] or context["intent"] or context["circumstances"])


def applies(context, participant=None, intent=None, circumstances=None) -> bool:
    """Whether something recorded for ``context`` answers this query."""
    query = set(circumstances or [])
    named = set(context["circumstances"])
    if context["participant"] and participant is None:
        return False
    if context["participant"] and context["participant"] != participant:
        return False
    if context["intent"] and intent is None:
        return False
    if context["intent"] and context["intent"] != intent:
        return False
    if named and not query:
        return False
    if named and not named <= query:
        return False
    return True


def _specificity(context) -> int:
    return int(bool(context["participant"])) + int(bool(context["intent"])) + int(bool(context["circumstances"]))


def _attention(labels: list[str]) -> bool:
    if "currently in progress" in labels:
        return True
    blocked = {"unnecessary", "superseded", "deferred", "paused", "waiting on dependency", "potentially pertinent"}
    if any(label in blocked for label in labels) and "subject to reconsideration" not in labels:
        return False
    if "ready to begin" in labels:
        return True
    if "subject to reconsideration" in labels and "undertaken" in labels:
        return True
    if "recommended" in labels and "pertinent" in labels and "waiting on dependency" not in labels:
        return True
    return False


def _respects(pertinence: dict[str, Any]) -> dict[str, str]:
    merged: dict[str, str] = {}
    for assessment in pertinence["assessments"]:
        for key, value in assessment["respects"].items():
            merged.setdefault(key, value)
    return merged


def _degree(pertinence: dict[str, Any]) -> str | None:
    for assessment in pertinence["assessments"]:
        if assessment.get("degree"):
            return assessment["degree"]
    return None
