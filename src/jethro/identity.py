"""Which task is meant, apart from how it is worded.

A task is its identifier. Two tasks can be worded alike and serve different
ends, and one task can be reworded without becoming another. Jethro cannot
tell from the words which it is, and does not try: it shows what is recorded
in common and what differs, and keeps the judgement of whoever can tell. When
nobody can yet, the doubt is kept as a relationship between two tasks.
"""

from __future__ import annotations


from jethro.errors import JethroError
from jethro.model import canonical_scope, no_context
from jethro.projection import _Index, intents_of, notice, outcome_standing
from jethro.refs import Ref, described, own_instance, own_ref, read_ref, ref_of

IDENTITIES = {
    "same": "It is that task, and nothing new is recorded about it.",
    "extends": "It is that task, which now also matters in another context.",
    "proposes": "It is that task, suggested to another participant.",
    "reopens": "It is that task, taken up again.",
    "distinct": "It is a task of its own.",
    "follows": "It is a task of its own that arose from that one.",
    "supersedes": "It is a task of its own that takes that one's place.",
    "uncertain": "It may be that task. It is kept apart until somebody can say.",
}
NEEDS_TASK = frozenset(IDENTITIES) - {"distinct"}

# The kinds that a reference to this workspace can name.
KINDS = {
    "task": "tasks", "participant": "participants", "intent": "intents", "outcome": "outcomes",
    "circumstance": "circumstances", "result": "results", "execution": "executions", "run": "runs",
    "process": "definitions", "relationship": "relationships", "condition": "conditions",
    "recurrence": "recurrences", "question": "reconsiderations", "ground": "grounds",
}


class TaskIdentity:
    """The part of ``Engine`` that says which task is meant."""

    def task_candidates(
        self, statement: str | None = None, *, participant: str | None = None, intent: str | None = None,
        outcome: str | None = None, references: list | None = None, also: list[str] | None = None, limit: int = 20,
    ) -> dict:
        """Existing tasks that share something recorded with the one described, and what is not shared.

        Only recorded facts are compared: the wording now or earlier, the
        outcome, and what a task rests on or arose from. That is a reason to
        look, and not a finding that two tasks are one. ``also`` adds tasks the
        caller thinks are close in meaning, so they are shown in the same way.
        """
        if limit < 1:
            raise JethroError("projection.limit", "limit must be at least 1")
        workspace = self._load()
        for collection, value in (("participants", participant), ("intents", intent), ("outcomes", outcome)):
            if value is not None:
                self._require(workspace, collection, value)
        for task_id in also or []:
            self._task(workspace, task_id)
        wanted, asked = None if statement is None else _plain(statement), set()
        for value in references or []:
            held = self._held_reference(workspace, self._ref(workspace, value))
            if held is not None:
                asked.add(held["id"])
        earlier = {}
        for event in workspace["events"]:
            if wanted is not None and event["kind"] == "statement_revised":
                if _plain((event.get("before") or {}).get("statement") or "") == wanted:
                    earlier.setdefault(event["task_id"], event["at"])
        index, found = _Index(workspace), []
        for task_id, task in workspace["tasks"].items():
            links = [rel for kind in ("rests_on", "about", "arises_from") for rel in index.by_source.get((kind, task_id), ())
                     if rel["target"] in asked]
            shares, differs = [], []
            if wanted is not None and _plain(task["statement"]) == wanted:
                shares.append({"what": "wording"})
            elif task_id in earlier:
                shares.append({"what": "earlier wording"})
            shares += [
                {"what": "reference", "ref": str(ref_of(workspace["references"][rel["target"]])), "as": rel["kind"]}
                for rel in links
            ]
            outcomes = [rel["target"] for rel in index.by_source.get(("contributes_to_outcome", task_id), ())]
            if outcome in outcomes:
                shares.append({"what": "outcome", "id": outcome})
            if not shares and task_id not in (also or []):
                continue
            people = sorted({rel["target"] for kind in ("proposed_for", "undertaken_by")
                             for rel in index.by_source.get((kind, task_id), ())})
            intents = sorted(intents_of(workspace, task_id, index))
            for what, value, held in (("intent", intent, intents), ("participant", participant, people),
                                      ("outcome", outcome, outcomes)):
                if value is not None and value in held and what != "outcome":
                    shares.append({"what": what, "id": value})
                elif value is not None and held and value not in held:
                    differs.append({"what": what, "asked": value, "held": held})
            found.append({
                "task_id": task_id, "ref": own_ref(workspace, "task", task_id), "revision": task["revision"],
                "statement": task["statement"], "outcome": outcome_standing(workspace, task_id),
                "intents": intents, "participants": people, "shares": shares, "differs": differs,
            })
        found.sort(key=lambda row: (-len(row["shares"]), len(row["differs"]), row["task_id"]))
        return {
            "schema": "jethro.candidates.v1", "total": len(found), "candidates": found[:limit],
            "identities": dict(IDENTITIES),
            "note": "Shared words or facts do not make two tasks one. Say which it is with establish_task.",
        }

    def establish_task(
        self, statement: str, *, because: str, identity: str | None = None, task_id: str | None = None,
        new_task_id: str | None = None, basis: str = "inferred", origin: str | None = None,
        participant: str | None = None, intent: str | None = None, circumstances: list[str] | None = None,
        outcome: str | None = None, arises_from: "Ref | str | dict | None" = None, evidence: list[str] | None = None,
        projected_by: str | None = None, delivery_id: str | None = None,
    ) -> dict:
        """Say what some work is: a task that exists, or one that does not yet.

        ``identity`` is the caller's judgement, one of ``IDENTITIES``. Without
        it, a new task is recorded only if nothing here shares its wording,
        outcome or origin. Otherwise nothing is recorded, ``status`` is
        ``undecided`` and the candidates are listed.

        The context makes the task pertinent there, and with a participant it
        is suggested to them. It is nobody's commitment. A repeated
        ``delivery_id`` returns the same task, so a retry makes no second one.
        """
        self._reason(because)
        if identity is not None and identity not in IDENTITIES:
            raise JethroError("task.identity", f"identity is one of {', '.join(IDENTITIES)}")
        if (identity in NEEDS_TASK) != (task_id is not None):
            raise JethroError("task.identity", "task_id names the existing task that same, extends, proposes, reopens, "
                              "follows, supersedes and uncertain are about, and only they take it")
        request = {"statement": statement, "identity": identity, "task_id": task_id, "new_task_id": new_task_id,
                   "participant": participant, "intent": intent, "circumstances": sorted(circumstances or []),
                   "outcome": outcome}
        workspace = self._load()
        earlier = self._delivered(workspace, delivery_id, request)
        if earlier is not None:
            return self._established(workspace, earlier["task_id"], earlier["identity"], created=False)
        if identity is None:
            seen = self.task_candidates(
                statement, participant=participant, intent=intent, outcome=outcome,
                references=[arises_from] if arises_from else None,
            )
            if seen["total"]:
                return {**seen, "status": "undecided", "task_id": None, "created": False}
            identity = "distinct"
        context = {"participant": participant, "intent": intent, "circumstances": circumstances}
        named = any(context.values())
        with self.batch():
            workspace = self._load()
            created = identity in {"distinct", "follows", "supersedes", "uncertain"}
            if created:
                new = self._add_task_in(
                    workspace, statement, task_id=new_task_id, basis=basis, origin=because if origin is None else origin,
                    projected_by=self._as_participant(workspace, projected_by),
                )["id"]
                if identity == "follows":
                    self.relate("succeeds", new, task_id, reason=because)
                elif identity == "supersedes":
                    self.supersede(task_id, because=because, successor_id=new)
                elif identity == "uncertain":
                    self.relate("may_be_same_as", new, task_id, reason=because)
                target = new
            else:
                target = task_id
                self._task(workspace, target)
            if identity == "extends" and not named:
                raise JethroError("task.identity", "say in which context the task now matters")
            if identity == "proposes" and participant is None:
                raise JethroError("task.identity", "say to whom the task is suggested")
            if identity == "reopens":
                self.reopen(target, because=because, evidence=evidence, **context)
            elif identity != "same":
                self._matters_in(workspace, target, because, evidence, outcome, context, created, identity)
            if arises_from is not None and identity != "same":
                self.rest_on(target, arises_from, because=because, kind="arises_from")
            self._event(workspace, target, "identity_judged", because, None, {
                "id": target, "status": identity, "successor_id": task_id if created and task_id else None})
            if delivery_id:
                workspace["deliveries"][delivery_id] = {
                    "id": delivery_id, "request": request, "task_id": target, "identity": identity, "at": self.clock(),
                }
            self._save(workspace)
        return self._established(self._load(), target, identity, created=created)

    def _matters_in(self, workspace, task_id, because, evidence, outcome, context, created, identity) -> None:
        """Relate the task to the ends and people named, and make it pertinent there."""
        def related(kind, target):
            return any(
                (rel["status"], rel["kind"], rel["source"], rel["target"]) == ("active", kind, task_id, target)
                for rel in workspace["relationships"].values()
            )

        if context["intent"] and not related("serves_intent", context["intent"]):
            self.relate("serves_intent", task_id, context["intent"], reason=because)
        if outcome and not related("contributes_to_outcome", outcome):
            self.relate("contributes_to_outcome", task_id, outcome, reason=because)
        if created or any(context.values()):
            self.set_pertinence(task_id, status="pertinent", because=because, basis="inferred", evidence=evidence,
                                **(context if any(context.values()) else {"scope": "*"}))
        who = context["participant"]
        if who and (created or identity == "proposes") and not related("proposed_for", who) and not related("undertaken_by", who):
            self.propose_for(task_id, who, because=because)

    def _established(self, workspace, task_id, identity, *, created) -> dict:
        task = workspace["tasks"][task_id]
        return {
            "schema": "jethro.candidates.v1", "status": "established", "identity": identity, "task_id": task_id,
            "ref": own_ref(workspace, "task", task_id), "revision": task["revision"], "statement": task["statement"],
            "created": created,
        }

    def settle_identity(self, task_id: str, other_id: str, *, same: bool, because: str) -> dict:
        """Say whether two tasks that may be one are one. ``task_id`` is the one that goes on.

        If they are, what the other was for and rested on becomes ``task_id``'s
        as well, where nothing there says otherwise, and the other is
        superseded by it. Its identifier still leads to it. What people
        undertook, did and concluded stays where they did it and is listed in
        ``left_where_it_was``, because nobody undertook or judged ``task_id``
        by that.
        """
        self._reason(because)
        if task_id == other_id or not isinstance(same, bool):
            raise JethroError("task.identity", "name two tasks, and say whether they are the same")
        with self.batch():
            workspace = self._load()
            self._task(workspace, task_id)
            self._task(workspace, other_id)
            for rel in list(workspace["relationships"].values()):
                if rel["status"] == "active" and rel["kind"] in {"may_be_same_as", "distinct_from", "same_as"} and {
                    rel["source"], rel["target"]} == {task_id, other_id}:
                    self.retire_relationship(rel["id"], reason=because)
            if not same:
                self.relate("distinct_from", other_id, task_id, reason=because)
                return {"task_id": task_id, "other_id": other_id, "same": False, "carried": [], "left_where_it_was": []}
            carried, left = [], []
            held = [rel for rel in workspace["relationships"].values() if rel["status"] == "active"]
            has = {(rel["kind"], rel["target"]) for rel in held if rel["source"] == task_id}
            for rel in held:
                if rel["source"] != other_id:
                    continue
                if rel["kind"] in {"serves_intent", "contributes_to_outcome", "rests_on", "about", "arises_from", "depends_on"}:
                    if (rel["kind"], rel["target"]) not in has and rel["target"] != task_id:
                        self.relate(rel["kind"], task_id, rel["target"], reason=rel["reason"], detail=dict(rel["detail"]),
                                    blocking=None)
                        carried.append({"kind": rel["kind"], "target": rel["target"]})
                elif rel["kind"] in {"undertaken_by", "proposed_for", "contributes_as", "evidenced_by", "realised_by"}:
                    left.append({"kind": rel["kind"], "target": rel["target"]})
            scopes = {row["scope"] for row in workspace["pertinences"].values() if row["active"] and row["task_id"] == task_id}
            for row in [row for row in workspace["pertinences"].values() if row["active"] and row["task_id"] == other_id]:
                if row["scope"] in scopes:
                    left.append({"kind": "pertinence", "target": row["scope"]})
                    continue
                context = row.get("context") or no_context()
                self._set_pertinence_in(
                    workspace, task_id, scope=canonical_scope(context), context=context, status=row["status"],
                    because=row["because"], basis=row["basis"], evidence=row["evidence"],
                )
                carried.append({"kind": "pertinence", "target": row["scope"]})
            self.relate("same_as", other_id, task_id, reason=because)
            self.supersede(other_id, because=because)
        return {"task_id": task_id, "other_id": other_id, "same": True, "carried": carried, "left_where_it_was": left}

    def task_at(self, task_id: str, revision: int | str) -> dict:
        """The task as it was worded at one of its revisions."""
        workspace = self._load()
        task = self._task(workspace, task_id)
        wordings = [
            (event["before"]["statement"], event["reason"]) for event in workspace["events"]
            if event["kind"] == "statement_revised" and event["task_id"] == task_id
        ]
        number = int(revision) if str(revision).isdecimal() else 0
        if not 1 <= number <= task["revision"]:
            raise JethroError("task.revision", f"{task_id} has revisions 1 to {task['revision']}")
        statement = task["statement"] if number == task["revision"] else wordings[number - 1][0]
        return {
            "task_id": task_id, "ref": own_ref(workspace, "task", task_id, number), "revision": number,
            "statement": statement, "current": number == task["revision"],
            "reworded_because": wordings[number - 2][1] if number > 1 else None,
        }

    def look_up(self, reference: "Ref | str | dict") -> dict:
        """What this workspace holds under a reference: one of its own records, or a thing its tasks refer to.

        A reference to another mind's workspace, or to something no task
        refers to, is answered with ``held: false`` and who to ask. Following a
        reference gives no permission that the caller did not have.
        """
        workspace = self._load()
        ref = self._ref(workspace, read_ref(reference))
        shown = {"schema": "jethro.record.v1", "ref": str(ref), "authority": ref.authority, "kind": ref.kind}
        if ref.authority != "jethro":
            held = self._held_reference(workspace, ref)
            if held is None:
                return {**shown, "held": False, "ask": ref.authority, "may_be": self._may_be(workspace, ref)}
            links = [rel for rel in workspace["relationships"].values()
                     if rel["target"] == held["id"] and rel["status"] == "active"]
            revisions = sorted(
                (row for row in workspace["known_revisions"].values() if row["reference_id"] == held["id"]),
                key=lambda row: row["position"],
            )
            return {
                **shown, "held": True, "ask": ref.authority, "record": described(held),
                "current": None if ref.revision is None or not held["order_known"] else ref.revision == held["revision"],
                "revisions": [
                    {key: row[key] for key in ("revision", "basis", "because", "evidence", "order", "at")} for row in revisions
                ],
                "tasks": [
                    {"task": own_ref(workspace, "task", rel["source"]), "relationship": rel["kind"],
                     "revision": rel["detail"].get("revision"), "because": rel["reason"]} for rel in links
                ],
            }
        if ref.instance != own_instance(workspace):
            return {**shown, "held": False, "ask": f"jethro:{ref.instance}" if ref.instance else "jethro", "may_be": []}
        if ref.kind not in KINDS:
            raise JethroError("reference.kind", f"this workspace holds {', '.join(sorted(KINDS))}")
        record = self._require(workspace, KINDS[ref.kind], ref.identifier)
        if ref.kind == "task":
            wording = self.task_at(ref.identifier, ref.revision or record["revision"])
            same_as = [rel["target"] for rel in workspace["relationships"].values()
                       if rel["kind"] == "same_as" and rel["status"] == "active" and rel["source"] == ref.identifier]
            return {**shown, "held": True, "current": wording["current"], "revision": wording["revision"],
                    "same_as": own_ref(workspace, "task", same_as[0]) if same_as else None,
                    "record": {**record, "statement": wording["statement"], "revision": wording["revision"]}}
        if ref.revision is not None:
            raise JethroError("task.revision", f"a {ref.kind} has no revisions here")
        if ref.kind == "question":
            record = notice(workspace, record)
        return {**shown, "held": True, "current": True, "record": dict(record)}


def _plain(text: str) -> str:
    return " ".join(text.casefold().split())
