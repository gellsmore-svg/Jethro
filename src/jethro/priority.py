"""What goes before what, in one context, and why.

Priority is a comparison and not a property of a task. Somebody judges that one task goes before another, for a participant,
an intent or some circumstances, and gives the reasons in words. Those judgements, and what waits for what, make a partial
order. Where nothing tells two tasks apart they stay side by side, and where judgements contradict each other that is shown.
No score is kept or computed.

The reasons stand under four tiers, because what is foundational and what is merely pressing are easily taken for one another:

- ``foundational``: other understanding or work rests on it;
- ``domain``: it matters within one field or body of work;
- ``intentional``: somebody means to achieve something by it;
- ``situational``: it matters because of how things are just now.

Time runs through all of them. A judgement can lapse at a time, it can come into question because what it cites has changed,
and a task that others keep being taken up ahead of is named, so that it is not put off for ever without anyone deciding so.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timezone
from typing import Any, Callable

from jethro.errors import JethroError
from jethro.model import no_context

KIND = "goes_before"
TIERS = ("foundational", "domain", "intentional", "situational")
# What a reason weighs. The last group says how things look, or what is possible, and is never by itself a reason to go first.
WEIGHS = ("dissonance", "value", "dependency", "consequence", "commitment", "timeliness", "readiness", "repetition", "recency", "capacity")
NOT_ENOUGH = {"readiness", "repetition", "recency", "capacity"}
OVERLOOKED = 3  # others taken up since it became pertinent, before a task is named as overlooked
DONE = {"realised", "superseded"}


def checked_reasons(reasons: Any) -> list[dict[str, str]]:
    if not isinstance(reasons, list) or not reasons:
        raise JethroError("priority.reasons", "say why, as a list of {tier, weighs, because}")
    found = []
    for row in reasons:
        if not isinstance(row, dict) or set(row) != {"tier", "weighs", "because"}:
            raise JethroError("priority.reasons", "each reason has tier, weighs and because")
        if row["tier"] not in TIERS:
            raise JethroError("priority.tier", f"tier is one of {', '.join(TIERS)}")
        if row["weighs"] not in WEIGHS:
            raise JethroError("priority.weighs", f"weighs is one of {', '.join(WEIGHS)}")
        text = row["because"]
        if not isinstance(text, str) or not text.strip() or text.strip().rstrip("%").replace(".", "", 1).isdigit():
            raise JethroError("priority.reasons", "a reason is said in words, not as a score")
        found.append({**row, "because": text.strip()})
    if {row["weighs"] for row in found} <= NOT_ENOUGH:
        raise JethroError("priority.reasons", "that something is recent, repeated, ready or affordable does not by itself make it matter more")
    return found


def moment(value: str | None) -> datetime | None:
    if value is None:
        return None
    try:
        found = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (AttributeError, ValueError):
        raise JethroError("priority.until", "holds_until is a time, such as 2026-12-31T12:00:00Z") from None
    return found if found.tzinfo else found.replace(tzinfo=timezone.utc)


def judgements(workspace: dict[str, Any]) -> list[dict[str, Any]]:
    return [rel for rel in workspace["relationships"].values() if rel["kind"] == KIND and rel["status"] == "active"]


def order(
    workspace: dict[str, Any], *, participant: str | None = None, intent: str | None = None, circumstances: list[str] | None = None,
    task_ids: list[str] | None = None, now: str, changed: Callable[[str], bool] | None = None,
) -> dict[str, Any]:
    """The open tasks that are pertinent here, in groups. Those in one group are not told apart.

    ``changed`` says of one piece of evidence whether it has been revised since it was cited. A judgement that cites such
    evidence still counts, and is listed under ``look_again``. No other judgement is touched by the change.
    """
    from jethro.projection import _Index, applies, blocking_edges, explain

    index, reports = _Index(workspace), {}
    for task in task_ids if task_ids is not None else workspace["tasks"]:
        if task not in workspace["tasks"]:
            raise JethroError("task.missing", f"unknown task {task}")
        report = explain(workspace, task, participant, intent, circumstances, index)
        if report["outcome"] not in DONE and report["pertinence"] == "pertinent":
            reports[task] = report

    edges: dict[str, dict[str, list[dict]]] = defaultdict(lambda: defaultdict(list))
    lapsed, again = [], []
    for rel in judgements(workspace):
        detail = rel["detail"]
        if rel["source"] not in reports or rel["target"] not in reports:
            continue  # one of them is finished, or does not matter here
        if not applies(detail.get("context") or no_context(), participant, intent, circumstances):
            continue
        said = {"judgement": rel["id"], "first": rel["source"], "then": rel["target"], "because": rel["reason"], "reasons": detail.get("reasons") or []}
        if (until := moment(detail.get("holds_until"))) and until <= moment(now):
            lapsed.append({**said, "lapsed_at": detail["holds_until"]})
            continue
        if changed is not None and (moved := [ref for ref in detail.get("evidence") or [] if changed(ref)]):
            again.append({**said, "changed": moved})
        edges[rel["source"]][rel["target"]].append(said)
    for waiting, needed, _ in blocking_edges(workspace):
        if waiting in reports and needed in reports:
            edges[needed][waiting].append({"first": needed, "then": waiting, "because": "It is needed first.", "reasons": []})

    groups, conflicts = _groups(reports, edges)
    waits = _waiting(workspace, reports, participant)
    rows = [[_row(task, reports[task], edges, waits[task]) for task in sorted(group, key=lambda task: (not _ready(reports[task]), waits[task]["since"] or "", task))]
            for group in groups]
    overlooked = [row["task_id"] for group in rows for row in group if row["ready"] and row["passed_over"] >= OVERLOOKED]
    first = next((row for group in rows for row in group if row["ready"]), None)
    return {
        "schema": "jethro.order.v1", "participant": participant, "intent": intent, "circumstances": list(circumstances or []), "at": now,
        "groups": rows, "next": first and first["task_id"], "contradictions": conflicts, "lapsed": lapsed, "look_again": again, "overlooked": overlooked,
        "note": "A partial order from recorded judgements and dependencies. Tasks in one group are not told apart, and are listed by how long they have waited.",
    }


def _ready(report: dict[str, Any]) -> bool:
    return not report["waiting"] and not report["dependency_dissonance"]


def _row(task, report, edges, waited) -> dict[str, Any]:
    ahead = [said for others in edges.values() for said in others.get(task, ())]
    return {"task_id": task, "ready": _ready(report), "outcome": report["outcome"], "before": [said for rows in edges.get(task, {}).values() for said in rows],
            "after": ahead, **waited}


def _groups(reports, edges) -> tuple[list[list[str]], list[dict]]:
    """Layers of the partial order. Tasks whose judgements go round in a circle share a layer, and the circle is reported."""
    component, members = _circles(reports, edges), defaultdict(list)
    for node in reports:
        members[component[node]].append(node)
    ahead: dict[int, set[int]] = {name: set() for name in members}
    for source, rows in edges.items():
        for target in rows:
            if component[source] != component[target]:
                ahead[component[target]].add(component[source])
    layers, placed = [], set()
    while len(placed) < len(members):
        layer = [name for name in members if name not in placed and ahead[name] <= placed]
        placed |= set(layer)
        layers.append([node for name in layer for node in members[name]])
    conflicts = [{"tasks": sorted(group), "because": [said for source in group for target, rows in edges.get(source, {}).items() if target in group for said in rows]}
                 for group in members.values() if len(group) > 1]
    return layers, conflicts


def _circles(nodes, edges) -> dict[str, int]:
    """Which circle each task belongs to. Written without recursion, so that a long chain is no trouble."""
    index, low, on, stack, found, count = {}, {}, set(), [], {}, 0
    for root in sorted(nodes):
        if root in index:
            continue
        work = [(root, iter(edges.get(root, {})))]
        index[root] = low[root] = count
        count += 1
        stack.append(root)
        on.add(root)
        while work:
            node, rest = work[-1]
            following = next(rest, None)
            if following is None:
                work.pop()
                if work:
                    low[work[-1][0]] = min(low[work[-1][0]], low[node])
                if low[node] == index[node]:
                    while True:
                        member = stack.pop()
                        on.discard(member)
                        found[member] = index[node]
                        if member == node:
                            break
            elif following not in index:
                index[following] = low[following] = count
                count += 1
                stack.append(following)
                on.add(following)
                work.append((following, iter(edges.get(following, {}))))
            elif following in on:
                low[node] = min(low[node], index[following])
    return found


def _waiting(workspace, reports, participant) -> dict[str, dict[str, Any]]:
    """Since when each task has been pertinent without being worked on, and how many others were taken up in that time."""
    begun = [(row["began_at"], row["task_id"]) for row in workspace["executions"].values() if row.get("began_at") and (participant is None or row["participant_id"] == participant)]
    # A judgement made again is no fresh start. It counts from when it last became pertinent, and from the last time it was worked on.
    since: dict[str, str] = {}
    for event in workspace["events"]:
        if event["kind"] == "pertinence_changed" and event["task_id"] in reports:
            before, after = (event.get("before") or {}).get("status"), (event.get("after") or {}).get("status")
            if after == "pertinent" and before != "pertinent" and (event["task_id"] not in since or before is not None):
                since[event["task_id"]] = event["at"]
    found = {}
    for task in reports:
        worked = [at for at, other in begun if other == task]
        start = max([*worked, since.get(task) or workspace["tasks"][task]["created_at"]])
        found[task] = {"since": start, "passed_over": len({other for at, other in begun if other != task and at > start})}
    return found
