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
from jethro.refs import RevisionOrder, own_ref, ref_of


def project(
    workspace: dict[str, Any],
    view: str,
    *,
    participant: str | None = None,
    intent: str | None = None,
    circumstances: list[str] | None = None,
    outcome: str | None = None,
    related_to: str | None = None,
    relationship: str | None = None,
    evidence: str | None = None,
    relies_on: str | None = None,
    limit: int = 50,
) -> dict[str, Any]:
    """The tasks one view shows in one context, each with why it is there.

    ``outcome``, ``related_to``, ``relationship``, ``evidence`` and
    ``relies_on`` narrow any view, and add their own reason. ``total`` counts
    what matched before ``limit``.
    """
    if view not in VIEWS:
        raise JethroError("projection.view", f"unknown view {view!r}")
    if limit < 1:
        raise JethroError("projection.limit", "limit must be at least 1")
    if view == "intent" and not intent:
        raise JethroError("projection.intent", "the intent view needs an intent id")
    if view in {"proposed", "undertaken", "attention"} and not participant:
        raise JethroError("projection.participant", f"the {view} view needs a participant id")

    index = _Index(workspace)
    narrowed = _narrowed(
        workspace, outcome=outcome, related_to=related_to, relationship=relationship,
        evidence=evidence, relies_on=relies_on,
    )
    if view == "recent":
        chosen = _recent(workspace, participant)
    else:
        chosen = {}
        for task_id in sorted(workspace["tasks"] if narrowed is None else narrowed):
            reasons = _reasons(
                workspace, workspace["tasks"][task_id], view, participant, intent, circumstances, index,
            )
            if reasons:
                chosen[task_id] = reasons
    if narrowed is not None:
        chosen = {task_id: [*rows, *narrowed[task_id]] for task_id, rows in chosen.items() if task_id in narrowed}
    items = [
        _item(workspace, workspace["tasks"][task_id], chosen[task_id], participant, intent, circumstances, index)
        for task_id in list(chosen)[:limit]
    ]
    return {
        "schema": "jethro.projection.v2",
        "view": view,
        "participant": participant,
        "intent": intent,
        "circumstances": list(circumstances or []),
        "narrowed_by": {
            key: value for key, value in (
                ("outcome", outcome), ("related_to", related_to), ("relationship", relationship),
                ("evidence", evidence), ("relies_on", relies_on),
            ) if value
        },
        "total": len(chosen),
        "items": items,
    }


def _narrowed(workspace, *, outcome, related_to, relationship, evidence, relies_on) -> dict[str, list[dict]] | None:
    """Tasks that satisfy every filter, each with the reason. None when there is no filter."""
    found: list[dict[str, list[dict]]] = []
    tasks = workspace["tasks"]
    if outcome:
        if outcome not in workspace["outcomes"]:
            raise JethroError("record.missing", f"{outcome} is not in outcomes")
        found.append({
            rel["source"]: [{"code": "contributes_to_outcome", "text": rel["reason"]}]
            for rel in _active(workspace, kind="contributes_to_outcome", target=outcome)
        })
    if related_to or relationship:
        rows: dict[str, list[dict]] = defaultdict(list)
        for rel in _active(workspace, kind=relationship):
            for end, other in ((rel["source"], rel["target"]), (rel["target"], rel["source"])):
                if end in tasks and related_to in {None, other}:
                    rows[end].append({"code": "related", "text": f"{rel['kind']} {other}: {rel['reason']}"})
        found.append(rows)
    if evidence:
        rows = defaultdict(list)
        for row in workspace["pertinences"].values():
            if row["active"] and evidence in row["evidence"]:
                rows[row["task_id"]].append({"code": "evidence", "text": f"cited for its pertinence: {row['because']}"})
        for result in workspace["results"].values():
            if evidence == result["id"] or evidence in (result.get("evidence") or []):
                rows[result["task_id"]].append({"code": "evidence", "text": f"supports a result: {result['summary']}"})
        for run in workspace["runs"].values():
            if evidence == run["id"]:
                rows[run["task_id"]].append({"code": "evidence", "text": "a process run of this task"})
        by_episode = grounds_by_episode(workspace)
        for note in workspace["reconsiderations"].values():
            for ground in grounds_of(note, by_episode):
                if evidence in ground["evidence"]:
                    rows[note["task_id"]].append({
                        "code": "evidence", "text": f"cited when it was reconsidered: {ground['because']}",
                    })
        found.append(rows)
    if relies_on:
        if relies_on not in tasks and relies_on not in workspace["references"]:
            raise JethroError("record.missing", f"{relies_on} is neither a task nor a reference")
        found.append({
            step["task_id"]: [{"code": "relies_on", "text": f"relies on {relies_on}, {step['depth']} step(s) away"}]
            for step in reliance_network(workspace, relies_on)[1:]
        })
    if not found:
        return None
    shared = set(found[0]).intersection(*found[1:])
    return {task_id: [reason for rows in found for reason in rows[task_id]] for task_id in shared}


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
        if dep["applies"] and not dep["met"]
    ]
    cycle_source = index.cycles if index is not None else blocking_cycles(workspace)
    cycles = [
        cycle for cycle in cycle_source
        if task_id in cycle["path"] and _together(workspace, cycle, participant, intent, circumstances)
    ]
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
    elif outcome == "uncertain":
        actionable = False
        because.append(uncertain_text(workspace, task_id, intent))
    elif outcome == "superseded":
        actionable = False
        because.append("the task has been superseded")
    elif outcome == "under_reconsideration":
        notices = open_notices(workspace, task_id, participant, intent, circumstances, index)
        because.extend(reconsideration_text(workspace, note, index) for note in notices)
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
        waiting = status == "pertinent" and outcome not in {"realised", "uncertain", "superseded"}
        for dep in unmet:
            because.append(_waiting_text(workspace, dep, index))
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


def _together(workspace, cycle, participant, intent, circumstances) -> bool:
    """Whether every relationship of this cycle holds in this context. If one does not, nothing is stuck here."""
    limits = [
        (workspace["relationships"][rel_id].get("detail") or {}).get("within") for rel_id in cycle["relationship_ids"] if rel_id
    ]
    return all(within is None or applies(within, participant, intent, circumstances) for within in limits)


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
    """The standing in one context.

    A result that was judged sufficient for one intent does not say so for
    another, and a notice for another context does not change this one. A
    result judged sufficient without naming an intent is ``uncertain`` for a
    particular one, until somebody says that it suffices there too.
    """
    rows = standings(workspace, task_id)
    if rows and rows[0]["status"] == "superseded":
        return "superseded"
    here = [
        row for row in rows
        if row["realised_count"] and applies(row["context"], participant, intent, circumstances)
    ]
    if not here:
        return "open"
    if all(row["status"] != "realised" for row in here) or open_notices(
        workspace, task_id, participant, intent, circumstances, index,
    ):
        return "under_reconsideration"
    return "realised" if any(row["status"] == "realised" and speaks_of(row, intent) for row in here) else "uncertain"


def speaks_of(row: dict[str, Any], intent: str | None) -> bool:
    """Whether a judgement says something about this intent. One that names none does so only with a reason."""
    return intent is None or row["context"]["intent"] == intent or bool(row.get("holds_everywhere_because"))


def standings(workspace: dict[str, Any], task_id: str) -> list[dict[str, Any]]:
    """What was concluded about this task: in no particular context, then in each particular one."""
    whole = workspace["realisations"].get(task_id)
    if whole is None:
        return []
    return [whole, *(workspace["realisations"][record_id] for record_id in whole["contextual"])]


def concluded(workspace: dict[str, Any], task_id: str, context: dict[str, Any]) -> bool:
    """Whether some result was judged sufficient in a context that this one touches."""
    rows = standings(workspace, task_id)
    return bool(rows) and rows[0]["status"] != "superseded" and any(
        row["realised_count"] and overlaps(row["context"], context) for row in rows
    )


def open_notices(
    workspace, task_id, participant=None, intent=None, circumstances=None, index: "_Index | None" = None,
) -> list[dict[str, Any]]:
    """Reconsiderations of this task that are pertinent in this context.

    A question asked in general can have been answered for one context. It
    stays open for the others, and later evidence opens it again for all.
    """
    rows = index.notices.get(task_id, ()) if index is not None else (
        note for note in workspace["reconsiderations"].values()
        if note["task_id"] == task_id and note["status"] == "pertinent"
    )
    return [
        note for note in rows
        if applies(note["context"], participant, intent, circumstances)
        and not settled_in(workspace, note, participant, intent, circumstances, index)
    ]


def settled_in(
    workspace, note, participant=None, intent=None, circumstances=None, index: "_Index | None" = None,
) -> bool:
    """Whether every reason this notice is open for has been answered in this context."""
    by_episode = index.grounds if index is not None else None
    return bool(note["settlements"]) and not unsettled(
        workspace, note, participant, intent, circumstances, by_episode=by_episode,
    )


def unsettled(
    workspace, note, participant=None, intent=None, circumstances=None, *, by_episode=None,
) -> list[dict[str, Any]]:
    """The grounds of this notice that nobody has answered in this context.

    Each answer covers the grounds there were when it was given, or only those
    it names. An answer that names no intent does not cover an intent for which
    this task has a judgement of its own: that judgement is still in question.
    """
    by_episode = grounds_by_episode(workspace) if by_episode is None else by_episode
    answers = [
        row for row in note["settlements"]
        if applies(row["context"], participant, intent, circumstances)
        and (speaks_of(row, intent) or intent not in judged_intents(workspace, note["task_id"]))
    ]
    return [
        ground for ground in grounds_of(note, by_episode)
        if not any(
            ground["position"] in row["only"] if row["only"] is not None else ground["position"] <= row["through_ground"]
            for row in answers
        )
    ]


def judged_intents(workspace: dict[str, Any], task_id: str) -> set[str]:
    """The intents for which some result of this task was judged on its own."""
    return {row["context"]["intent"] for row in standings(workspace, task_id)[1:]
            if row["realised_count"] and row["context"]["intent"]}


def grounds_by_episode(workspace: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
    """The reasons that raise a question. Another wording of one is kept beside it and asks nothing."""
    found: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for ground in workspace["grounds"].values():
        if not ground.get("restates"):
            found[ground["episode"]].append(ground)
    for rows in found.values():
        rows.sort(key=lambda row: row["position"])
    return found


def grounds_of(note: dict[str, Any], by_episode: dict[str, list[dict[str, Any]]]) -> list[dict[str, Any]]:
    """Every reason and piece of evidence this notice was open for, in the order it arrived."""
    last = note["through_ground"]
    return [
        ground for ground in by_episode.get(note["episode"], ())
        if ground["position"] >= note["from_ground"] and (last is None or ground["position"] <= last)
        and ground["position"] not in note["not_for"]
    ]


def notice(workspace, note, by_episode: dict[str, list[dict[str, Any]]] | None = None) -> dict[str, Any]:
    """A notice with the reasons and evidence it refers to. The latest 100 are listed and all are counted."""
    grounds = grounds_of(note, grounds_by_episode(workspace) if by_episode is None else by_episode)
    return {
        **note,
        "origin": _origin(workspace, note, grounds),
        "because": _joined(list(dict.fromkeys(ground["because"] for ground in grounds))),
        "evidence": list(dict.fromkeys(item for ground in grounds for item in ground["evidence"])),
        "grounds": [
            {**{key: ground.get(key) for key in (
                "id", "because", "evidence", "revision", "changed_understanding", "by", "delivery_id", "at")},
             "aspects": list(ground.get("aspects") or [])}
            for ground in grounds[-100:]
        ],
        "grounds_total": len(grounds),
    }


def _origin(workspace, note, grounds) -> str:
    """What came into question, at the latest revision that this notice was raised for."""
    if not note["origin_reference_id"]:
        return own_ref(workspace, "task", note["origin_task_id"])
    held = workspace["references"][note["origin_reference_id"]]
    revisions = [ground["revision"] for ground in grounds if ground.get("revision")]
    return str(ref_of(held, revisions[-1] if revisions else held["revision"]))


def _joined(reasons: list[str], most: int = 5) -> str:
    earlier = [f"({len(reasons) - most} earlier reasons)"] if len(reasons) > most else []
    return "; ".join([*earlier, *reasons[-most:]])


def cooperating(workspace: dict[str, Any], record: dict[str, Any]) -> set[str]:
    """This execution and those it works with, through any that it or they joined."""
    rows = {row["id"]: row for row in workspace["executions"].values() if row["task_id"] == record["task_id"]}
    rows[record["id"]] = record
    group, grew = {record["id"]}, True
    while grew:
        grew = False
        for row in rows.values():
            if row.get("joins") and (row["id"] in group) != (row["joins"] in group):
                group |= {row["id"], row["joins"]}
                grew = True
    return group


def outcome_history(workspace: dict[str, Any], task_id: str) -> list[dict[str, Any]]:
    """Every change of outcome standing, oldest first, from the records that hold it."""
    ids = {row["id"] for row in standings(workspace, task_id)}
    found = []
    for archive in workspace["archives"].values():
        if archive["record_id"] in ids:
            old = archive["record"]
            # 0.1 kept only the standing itself.
            found.extend(dict(entry) for entry in old.get("history") or [
                {key: old[key] for key in ("status", "because", "at", "evidence_ids") if key in old}
            ])
    for event in workspace["events"]:
        after = event.get("after") or {}
        if event["kind"].startswith("outcome_") and after.get("id") in ids:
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
    unused = {
        rel["target"] for rel in _active(workspace, kind="evidenced_by", source=task_id)
        if not (rel.get("detail") or {}).get("establishes_outcome")
    }
    rows = [row for row in workspace["results"].values() if row["task_id"] == task_id and row["id"] not in unused]
    found.extend(row["id"] for row in sorted(rows, key=lambda row: row["at"] or ""))
    return list(dict.fromkeys(found))


def relies(rel: dict[str, Any]) -> tuple[str, str] | None:
    """The task whose outcome relies on something, and what it relies on, if this relationship says so."""
    if rel["kind"] == "rests_on":
        return rel["source"], rel["target"]
    if not _blocks(rel) or (rel.get("detail") or {}).get("reliance") == "order_only":
        return None
    if rel["kind"] == "depends_on":
        return rel["source"], rel["target"]
    if rel["kind"] == "enables":
        return rel["target"], rel["source"]
    return None


def reliance_network(
    workspace: dict[str, Any], origin: str, *, stop=frozenset(), ground: dict[str, Any] | None = None,
    context: dict[str, Any] | None = None, noticed=frozenset(),
) -> list[dict[str, Any]]:
    """The origin, then every task whose outcome relies on it, nearest first.

    The origin is a task, or a reference that tasks rest on. Each task appears
    once, with its ``depth``, the task before it on one shortest path, and
    every task through which it was reached. A relationship that only orders
    the work is not followed.
    Tasks in ``stop`` are neither listed nor followed.

    ``ground`` says what changed at the origin, and then a task that relies
    only on another aspect of it, or already on that revision or a later one,
    is passed over. ``context`` passes over reliance that holds in other
    contexts only. A task in ``noticed`` was asked about already, and is
    followed whatever its link says by now.
    """
    if origin in stop:
        return []
    order = None
    if ground and ground.get("revision") and origin in workspace["references"]:
        order = RevisionOrder(workspace["references"][origin], workspace["known_revisions"].values())
    dependents: dict[str, list[tuple[str, str]]] = defaultdict(list)
    for rel in _active(workspace):
        ends = relies(rel)
        if ends is None:
            continue
        detail = rel.get("detail") or {}
        if context is not None and detail.get("within") and not overlaps(detail["within"], context):
            continue
        if ends[1] == origin and ends[0] not in noticed and ground and not _touches(detail, ground, order):
            continue
        dependents[ends[1]].append((ends[0], rel["id"]))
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


def _touches(detail: dict[str, Any], ground: dict[str, Any], order: "RevisionOrder | None") -> bool:
    """Whether what changed is something this reliance named. When either names no aspect, it may be."""
    aspects, changed = detail.get("aspects") or [], ground.get("aspects") or []
    if aspects and changed and not set(aspects) & set(changed):
        return False
    relied_on = detail.get("revision")
    if order is None or relied_on is None:
        return True
    return relied_on != ground["revision"] and not order.passed(ground["revision"], relied_on)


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
    context = (participant, intent, circumstances)
    if index is not None:
        edges = index.deps.get(task_id, [])
    else:
        edges = [(prerequisite, rel) for dependent, prerequisite, rel in blocking_edges(workspace) if dependent == task_id]
    found = []
    for prerequisite, rel in edges:
        detail = rel.get("detail") or {}
        standing = outcome_standing(
            workspace, prerequisite, participant=participant, intent=intent, circumstances=circumstances, index=index,
        )
        found.append({
            "relationship_id": rel["id"],
            "kind": rel["kind"],
            "task_id": prerequisite,
            "applies": not detail.get("within") or applies(detail["within"], *context),
            "met": standing == "realised",
            "standing": standing,
            "aspects": list(detail.get("aspects") or []),
            "within": detail.get("within"),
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
    if outcome == "uncertain":
        labels.append("sufficiency uncertain")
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
    if view == "all":
        return [{"code": "recorded", "text": _pertinence_text(workspace, task_id, participant, intent, circumstances, index)}]
    if view == "realised":
        if outcome_standing(
            workspace, task_id, participant=participant, intent=intent, circumstances=circumstances, index=index,
        ) != "realised":
            return []
        return [{"code": "realised", "text": realised_text(workspace, task_id, participant, intent, circumstances)}]
    if view == "uncertain":
        asked = unjudged_intents(workspace, task_id, index, participant, circumstances)
        if intent is not None:
            here = outcome_standing(
                workspace, task_id, participant=participant, intent=intent, circumstances=circumstances, index=index,
            )
            asked = [intent] if here == "uncertain" else []
        return [{"code": "sufficiency_uncertain", "text": uncertain_text(workspace, task_id, one)} for one in asked]
    if view == "blocked":
        report = explain(workspace, task_id, participant, intent, circumstances, index=index)
        return [{"code": "blocked", "text": text} for text in _obstacles(report)]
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
        "ref": own_ref(workspace, "task", task["id"]),
        "revision": task["revision"],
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
        "aspects": aspects(workspace, task["id"], participant, intent, circumstances, index, report, standing),
        "by_intent": by_intent(workspace, task["id"], participant, circumstances, index),
        "factors": factors(workspace, task["id"], participant, intent, circumstances, index, report, standing),
    }


def aspects(
    workspace, task_id, participant=None, intent=None, circumstances=None,
    index: "_Index | None" = None, report=None, standing=None,
) -> list[dict[str, Any]]:
    """Everything that is true of the task here, each with why. Several can hold at once."""
    context = (participant, intent, circumstances)
    index = index or _Index(workspace)
    report = report or explain(workspace, task_id, *context, index=index)
    standing = standing or standing_of(workspace, task_id, *context, index=index, report=report)
    detail = report["pertinence_detail"]
    found = []

    def add(name: str, because) -> None:
        found.append({"aspect": name, "because": because if isinstance(because, list) else [because]})

    status = standing["pertinence"]
    if status in {"pertinent", "potential", "deferred"}:
        add({"pertinent": "pertinent", "potential": "potentially pertinent", "deferred": "deferred"}[status],
            [row["because"] for row in detail["assessments"]])
    if detail["unresolved"]:
        add("pertinence disputed", [f"{row['status']}: {row['because']}" for row in detail["assessments"]])
    for name, kind in (("suggested", "proposed_for"), ("undertaken", "undertaken_by")):
        people = [rel for rel in index.by_source.get((kind, task_id), ()) if participant in {None, rel["target"]}]
        if name == "suggested":
            accepted = _party(workspace, task_id, "undertaken_by", index)
            people = [rel for rel in people if rel["target"] not in accepted]
        if people:
            add(name, [f"{rel['target']}: {rel['reason']}" for rel in people])
    if report["actionable"]:
        add("actionable", report["because"][-1])
    running = [
        row for row in index.executions.get(task_id, ())
        if row["status"] == "in_progress" and participant in {None, row["participant_id"]}
    ]
    if running:
        add("in progress", [f"{row['participant_id']}: {row['because']}" for row in running])
    obstacles = _obstacles(report)
    if obstacles:
        add("blocked", obstacles)
    if report["outcome"] == "realised":
        add("realised", realised_text(workspace, task_id, *context))
    if report["outcome"] == "uncertain":
        add("sufficiency uncertain", uncertain_text(workspace, task_id, intent))
    if report["outcome"] == "under_reconsideration":
        notes = open_notices(workspace, task_id, *context, index)
        add("requires reconsideration", [reconsideration_text(workspace, note, index) for note in notes]
            or "a previous realisation is being reconsidered")
    if status == "unnecessary":
        add("no longer pertinent", detail["because"])
    elif report["outcome"] == "superseded":
        add("no longer pertinent", workspace["realisations"][task_id]["because"])
    return found


def _obstacles(report: dict[str, Any]) -> list[str]:
    """What stands in the way, apart from nobody having taken the task up."""
    if report["outcome"] in {"realised", "uncertain", "superseded"} or report["pertinence"] == "unnecessary":
        return []
    return [text for text in report["because"] if text.startswith(("waiting on ", "blocking cycle: "))]


def uncertain_text(workspace, task_id, intent) -> str:
    row = next(row for row in standings(workspace, task_id) if row["realised_count"] and not row["context"]["intent"])
    return (
        f"a result was judged sufficient ({row['because']}), and nobody has said whether it suffices for {intent}; "
        "record_sufficiency can say so"
    )


def unjudged_intents(workspace, task_id, index: "_Index", participant=None, circumstances=None) -> list[str]:
    """Intents the task serves for which it is unknown whether its result suffices."""
    return [
        intent_id for intent_id in sorted(intents_of(workspace, task_id, index))
        if outcome_standing(
            workspace, task_id, participant=participant, intent=intent_id, circumstances=circumstances, index=index,
        ) == "uncertain"
    ]


def realised_text(workspace, task_id, participant=None, intent=None, circumstances=None) -> str:
    rows = [
        row for row in standings(workspace, task_id)
        if row["status"] == "realised" and applies(row["context"], participant, intent, circumstances)
        and speaks_of(row, intent)
    ]
    return max(rows, key=lambda row: _specificity(row["context"]))["because"] if rows else ""


def intents_of(workspace, task_id, index: "_Index") -> dict[str, dict[str, Any]]:
    """Each intent the task bears on, and how: directly, through an outcome, or by an assessment."""
    found: dict[str, dict[str, Any]] = {}
    for rel in index.by_source.get(("serves_intent", task_id), ()):
        found.setdefault(rel["target"], {"serves": rel["reason"], "through_outcome": None})
    for rel in index.by_source.get(("contributes_to_outcome", task_id), ()):
        intent_id = workspace["outcomes"][rel["target"]]["intent_id"]
        found.setdefault(intent_id, {"serves": rel["reason"], "through_outcome": rel["target"]})
    for intent_id in index.assessed_intents.get(task_id, ()):
        found.setdefault(intent_id, {"serves": None, "through_outcome": None})
    return found


def by_intent(workspace, task_id, participant=None, circumstances=None, index: "_Index | None" = None) -> list[dict]:
    """The same task seen for each intent it bears on. Its reasons and standing can differ between them."""
    index = index or _Index(workspace)
    found = []
    for intent_id, how in sorted(intents_of(workspace, task_id, index).items()):
        status, detail = resolve_pertinence(workspace, task_id, participant, intent_id, circumstances, index=index)
        found.append({
            "intent_id": intent_id,
            "statement": workspace["intents"][intent_id]["statement"],
            **how,
            "pertinence": status,
            "unresolved": detail["unresolved"],
            "because": [row["because"] for row in detail["assessments"]],
            "degree": _degree(detail),
            "respects": _respects(detail),
            "outcome": outcome_standing(
                workspace, task_id, participant=participant, intent=intent_id, circumstances=circumstances, index=index,
            ),
        })
    return found


def factors(
    workspace, task_id, participant=None, intent=None, circumstances=None,
    index: "_Index | None" = None, report=None, standing=None,
) -> list[dict[str, Any]]:
    """What bears on doing this before something else, as recorded. No score, and no order.

    How much one factor counts against another depends on whose attention it
    is, so that judgement is left to the reader.
    """
    context = (participant, intent, circumstances)
    index = index or _Index(workspace)
    report = report or explain(workspace, task_id, *context, index=index)
    standing = standing or standing_of(workspace, task_id, *context, index=index, report=report)
    found = []
    for row in report["pertinence_detail"]["assessments"]:
        if row["degree"]:
            found.append({"factor": "degree", "because": row["degree"], "assessment_id": row["id"]})
        for respect, phrase in sorted(row["respects"].items()):
            found.append({"factor": respect, "because": phrase, "assessment_id": row["id"]})
    waiting = _waiting_for(workspace, task_id, index, context) if report["outcome"] != "realised" else []
    if waiting:
        found.append({
            "factor": "others wait for it", "because": f"{len(waiting)} pertinent task(s) wait for this outcome",
            "task_ids": waiting[:10],
        })
    served = [
        intent_id for intent_id in sorted(intents_of(workspace, task_id, index))
        if resolve_pertinence(workspace, task_id, participant, intent_id, circumstances, index=index)[0] == "pertinent"
    ]
    if len(served) > 1:
        found.append({"factor": "several intents", "because": f"pertinent to {len(served)} intents", "intent_ids": served})
    if standing["commitment"] in {"undertaken", "shared"}:
        found.append({"factor": "commitment", "because": "somebody has undertaken it"})
    if standing["execution"] in {"in_progress", "paused"}:
        found.append({"factor": "work begun", "because": f"work is {standing['execution'].replace('_', ' ')}"})
    if report["outcome"] == "under_reconsideration":
        found.append({"factor": "reconsideration", "because": "an earlier result may no longer suffice"})
    for text in _obstacles(report):
        found.append({"factor": "cannot proceed yet", "because": text})
    return found


def _waiting_for(workspace, task_id, index: "_Index", context) -> list[str]:
    """Unrealised pertinent tasks that wait for this one, directly or through others, nearest first."""
    seen, queue, found = {task_id}, deque([task_id]), []
    while queue:
        for dependent, rel in index.dependents.get(queue.popleft(), ()):
            within = (rel.get("detail") or {}).get("within")
            if dependent in seen or within and not applies(within, *context):
                continue
            seen.add(dependent)
            queue.append(dependent)
            standing = outcome_standing(workspace, dependent, participant=None, intent=context[1],
                                        circumstances=context[2], index=index)
            if standing in {"open", "under_reconsideration"} and resolve_pertinence(
                workspace, dependent, *context, index=index,
            )[0] == "pertinent":
                found.append(dependent)
    return found


def compare(
    workspace, task_ids: list[str], participant=None, intent=None, circumstances=None,
) -> dict[str, Any]:
    """Two or more tasks side by side, by what bears on their relative priority."""
    if len(set(task_ids)) < 2:
        raise JethroError("projection.compare", "compare needs at least two tasks")
    index = _Index(workspace)
    rows = [
        {"task_id": task_id, "factors": factors(workspace, task_id, participant, intent, circumstances, index)}
        for task_id in dict.fromkeys(task_ids)
    ]
    held = [{(row["factor"], row["because"]) for row in item["factors"]} for item in rows]
    common = set.intersection(*held)
    return {
        "schema": "jethro.comparison.v1",
        "participant": participant, "intent": intent, "circumstances": list(circumstances or []),
        "tasks": rows,
        "differs_in": sorted({name for one in held for name, because in one - common}),
        "note": "These are the recorded factors. Jethro does not rank them.",
    }


def _recent(workspace, participant) -> dict[str, list[dict[str, str]]]:
    grouped: dict[str, list[dict[str, str]]] = {}
    for event in reversed(workspace["events"]):
        task_id = event.get("task_id")
        if not task_id or task_id not in workspace["tasks"]:
            continue
        if participant and not _event_concerns(workspace, event, participant):
            continue
        grouped.setdefault(task_id, []).append({
            "code": "recently_changed",
            "text": event["reason"],
            "event": event["kind"],
            "at": event["at"],
        })
    return grouped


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


def reconsideration_text(workspace: dict[str, Any], note: dict[str, Any], index: "_Index | None" = None) -> str:
    shown = notice(workspace, note, None if index is None else index.grounds)
    because = shown["because"]
    if note["task_id"] == note["origin_task_id"]:
        return f"a previous realisation is being reconsidered: {because}"
    path = reconsideration_path(workspace, note)["path"]
    if len(path) > 8:
        path = [*path[:3], f"({len(path) - 6} more)", *path[-3:]]
    if note["origin_reference_id"]:
        origin, change = shown["origin"], "changed"
        path[0] = origin
    else:
        origin, change = note["origin_task_id"], "is being reconsidered"
    return f"a previous realisation relies on {origin}, which {change}: {because} (through {' -> '.join(path)})"


def _waiting_text(workspace, dep, index: "_Index | None" = None) -> str:
    target = dep["task_id"]
    people = sorted(
        _party(workspace, target, "undertaken_by", index) | _party(workspace, target, "proposed_for", index)
    )
    who = f" ({', '.join(people)})" if people else ""
    statement = workspace["tasks"].get(target, {}).get("statement", target)
    doubt = " (a result exists; whether it suffices for this intent has not been judged)" if dep["standing"] == "uncertain" else ""
    return f"waiting on {target}{who}: {statement}{doubt}"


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
        self.grounds = grounds_by_episode(workspace)
        self.dependents: dict[str, list[tuple[str, dict]]] = defaultdict(list)
        for dependent, rows in self.deps.items():
            for prerequisite, rel in rows:
                self.dependents[prerequisite].append((dependent, rel))
        self.assessed_intents: dict[str, set[str]] = defaultdict(set)
        for task_id, rows in self.pertinences.items():
            self.assessed_intents[task_id] = {
                row["context"]["intent"] for row in rows if (row.get("context") or {}).get("intent")
            }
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


def overlaps(one: dict[str, Any], other: dict[str, Any]) -> bool:
    """Whether some situation belongs to both contexts. Two different intents share none."""
    return all(not one[key] or not other[key] or one[key] == other[key] for key in ("participant", "intent"))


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
    if "sufficiency uncertain" in labels and "undertaken" in labels:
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
