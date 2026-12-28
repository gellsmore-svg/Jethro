"""Task operations.

The methods record facts. They do not infer new tasks, call a model, or start
work because a recommendation exists.
"""

from __future__ import annotations

from contextlib import contextmanager
from typing import Any, Callable, Iterator

from jethro.caller import Caller
from jethro.errors import JethroError
from jethro.identity import TaskIdentity
from jethro.model import (
    BASES,
    CONTRIBUTIONS,
    PERTINENCE_STATUSES,
    RELATION_KINDS,
    RELIANCES,
    RESPECTS,
    canonical_scope,
    check_id,
    contextual_id,
    empty_workspace,
    new_id,
    no_context,
    standing_id,
)
from jethro.navigation import card, explanation
from jethro.projection import (
    applies,
    blocking_dependencies,
    compare,
    concluded,
    cooperating,
    cycle_through,
    evidence_ids,
    grounds_by_episode,
    grounds_of,
    is_unconstrained,
    outcome_history,
    outcome_standing,
    overlaps,
    project,
    reliance_network,
    standings,
    unsettled,
)
from jethro import priority
from jethro.propagation import Propagation
from jethro.refs import evidence_key, ref_of
from jethro.store import JsonStore

Clock = Callable[[], str]


class Engine(TaskIdentity, Propagation):
    """``caller`` is bound by the host that opened the engine. See ``jethro.caller``."""

    def __init__(self, store: JsonStore | None = None, *, clock: Clock | None = None, caller: Caller | None = None):
        self.store = store or JsonStore()
        self.caller = caller
        self.clock = clock or _default_clock
        self._pending: dict[str, Any] | None = None
        self._feeding = False

    def add_participant(self, participant_id: str, name: str, kind: str) -> dict:
        check_id(participant_id)
        if kind not in {"human", "digital_mind", "other"}:
            raise JethroError("participant.kind", "kind must be human, digital_mind or other")
        workspace = self._load()
        if participant_id in workspace["participants"]:
            raise JethroError("participant.exists", participant_id)
        record = {"id": participant_id, "name": name, "kind": kind}
        workspace["participants"][participant_id] = record
        self._event(workspace, None, "participant_added", f"added participant {name}", None, record)
        self._save(workspace)
        return record

    def add_intent(self, intent_id: str, statement: str, *, holder: str | None = None) -> dict:
        return self._add_named(intent_id, "intents", {"statement": statement, "holder": holder})

    def add_outcome(self, outcome_id: str, statement: str, *, intent_id: str) -> dict:
        workspace = self._load()
        self._require(workspace, "intents", intent_id)
        return self._add_named(outcome_id, "outcomes", {"statement": statement, "intent_id": intent_id})

    def add_circumstance(self, circumstance_id: str, statement: str) -> dict:
        return self._add_named(circumstance_id, "circumstances", {"statement": statement})

    def add_task(
        self,
        statement: str,
        *,
        task_id: str | None = None,
        basis: str = "stated",
        origin: str = "",
        source: str = "",
        projected_by: str | None = None,
    ) -> dict:
        """Record a task. ``projected_by`` is the participant whose thinking produced it.

        That participant has not thereby undertaken it, and neither has anyone else.
        """
        if basis not in BASES:
            raise JethroError("task.basis", f"basis must be one of {sorted(BASES)}")
        if not statement.strip():
            raise JethroError("task.statement", "a task needs a statement")
        workspace = self._load()
        projected_by = self._as_participant(workspace, projected_by)
        task = self._add_task_in(
            workspace, statement, task_id=task_id, basis=basis, origin=origin, source=source,
            projected_by=projected_by,
        )
        self._save(workspace)
        return task

    def revise_statement(self, task_id: str, statement: str, *, reason: str) -> dict:
        """Word the same task differently. It keeps its identity, and each wording is one revision of it."""
        self._reason(reason)
        workspace = self._load()
        task = self._task(workspace, task_id)
        if not isinstance(statement, str) or not statement.strip():
            raise JethroError("task.statement", "a task needs a statement")
        if statement == task["statement"]:
            return task
        before = {"statement": task["statement"], "revision": task["revision"]}
        task["statement"] = statement
        task["revision"] += 1
        task["updated_at"] = self.clock()
        self._event(workspace, task_id, "statement_revised", reason, before, task)
        self._save(workspace)
        return task

    def relate(
        self,
        kind: str,
        source: str,
        target: str,
        *,
        reason: str,
        blocking: bool | None = None,
        detail: dict | None = None,
    ) -> dict:
        """Relate two things. ``detail`` can qualify what one task relies on in another, or in a reference.

        ``aspects`` names the parts of the result that are relied on. Then a
        change to other parts does not touch this task. The names mean
        something to the caller, and Jethro only compares them. ``within`` says
        for which participant, intent or circumstances the dependency holds.
        """
        self._reason(reason)
        spec = RELATION_KINDS.get(kind)
        if spec is None:
            raise JethroError("relation.kind", f"unknown relationship {kind}")
        family, structural, default_blocking = spec
        if blocking is None:
            blocking = default_blocking
        elif kind != "enables" or not isinstance(blocking, bool):
            raise JethroError("relation.blocking", "only enables accepts an explicit blocking flag")
        if kind == priority.KIND and not (detail or {}).get("reasons"):
            raise JethroError("priority.reasons", "use prefer, which asks for the reasons")
        reliance = (detail or {}).get("reliance")
        if reliance is not None and (reliance not in RELIANCES or not blocking):
            raise JethroError("relation.reliance", f"a blocking relationship's reliance is one of {sorted(RELIANCES)}")
        workspace = self._load()
        detail = self._reliance_detail(workspace, kind, detail)
        self._endpoint(workspace, kind, "source", source)
        self._endpoint(workspace, kind, "target", target)
        if source == target:
            raise JethroError("relation.loop", "a relationship needs two ends")
        if kind == "undertaken_by":
            self._speaking_for(target)
        record = self._relationship(
            workspace, kind, source, target, reason, blocking=blocking, detail=detail,
            family=family, structural=structural,
        )
        task_id = source if source in workspace["tasks"] else None
        self._event(workspace, task_id, "relationship_added", reason, None, record)
        if record["blocking"]:
            self._record_new_cycle(workspace, record, reason)
        self._save(workspace)
        return record

    def retire_relationship(self, relationship_id: str, *, reason: str) -> dict:
        self._reason(reason)
        workspace = self._load()
        rel = workspace["relationships"].get(relationship_id)
        if rel is None:
            raise JethroError("relation.missing", relationship_id)
        if rel["kind"] == "undertaken_by":
            self._speaking_for(rel["target"])
        before = rel["status"]
        rel["status"] = "retired"
        if rel["kind"] in {"becomes_pertinent_when", "reopens_when"}:
            condition = workspace["conditions"].get(rel["target"])
            if condition and condition["status"] == "waiting":
                condition["status"] = "retired"
        for dissonance in workspace["dissonances"].values():
            if rel["id"] in (dissonance.get("relationship_ids") or []) and dissonance["status"] == "unresolved":
                dissonance["status"] = "retired_edge"
                dissonance["retired_because"] = reason
        task_id = rel["source"] if rel["source"] in workspace["tasks"] else None
        self._event(
            workspace, task_id, "relationship_retired", reason,
            {"id": relationship_id, "status": before},
            {"id": relationship_id, "status": "retired"},
        )
        self._save(workspace)
        return rel

    def set_pertinence(
        self,
        task_id: str,
        *,
        scope: str | None = None,
        status: str,
        because: str,
        basis: str = "stated",
        participant: str | None = None,
        intent: str | None = None,
        circumstances: list[str] | None = None,
        respects: dict | None = None,
        degree: str | None = None,
        evidence: list[str] | None = None,
    ) -> dict:
        self._reason(because)
        if status not in PERTINENCE_STATUSES:
            raise JethroError("pertinence.status", f"status must be one of {sorted(PERTINENCE_STATUSES)}")
        if basis not in BASES:
            raise JethroError("task.basis", f"basis must be one of {sorted(BASES)}")
        respects = self._respects(respects)
        degree = self._degree(degree)
        workspace = self._load()
        self._task(workspace, task_id)
        scope, context = self._pertinence_context(
            workspace, scope, participant, intent, circumstances,
        )
        previous = [
            row for row in workspace["pertinences"].values()
            if row["active"] and row["task_id"] == task_id and row["scope"] == scope
        ]
        for row in previous:
            row["active"] = False
        record = {
            "id": new_id("pert"),
            "task_id": task_id,
            "scope": scope,
            "context": context,
            "status": status,
            "because": because,
            "basis": basis,
            "respects": respects,
            "degree": degree,
            "evidence": list(evidence or []),
            "active": True,
            "at": self.clock(),
        }
        workspace["pertinences"][record["id"]] = record
        self._event(
            workspace, task_id, "pertinence_changed", because,
            previous[-1] if previous else None, record,
        )
        self._save(workspace)
        return record

    def prefer(
        self, first: str, then: str, *, because: str, reasons: list[dict], participant: str | None = None, intent: str | None = None,
        circumstances: list[str] | None = None, evidence: list[str] | None = None, holds_until: str | None = None,
    ) -> dict:
        """Judge that one task goes before another in one context, and why.

        ``reasons`` is a list of ``{tier, weighs, because}``. See ``jethro.priority``. A judgement of the same two tasks in
        the same context replaces the earlier one, whichever way that went, and every other judgement stays as it was.
        """
        self._reason(because)
        reasons, evidence = priority.checked_reasons(reasons), _cited(evidence)
        priority.moment(holds_until)
        with self.batch():
            workspace = self._load()
            self._task(workspace, first), self._task(workspace, then)
            _, context = self._pertinence_context(workspace, None, participant, intent, circumstances)
            detail = {"context": context, "reasons": reasons, "evidence": evidence, "holds_until": holds_until}
            for rel in priority.judgements(workspace):
                if {rel["source"], rel["target"]} == {first, then} and rel["detail"]["context"] == context:
                    if (rel["source"], rel["reason"], rel["detail"]) == (first, because, detail):
                        return rel
                    self.retire_relationship(rel["id"], reason=f"Judged anew: {because}")
            return self.relate(priority.KIND, first, then, reason=because, detail=detail)

    def order(self, **about) -> dict:
        """The pertinent open tasks in one context, in groups, by what goes before what. See ``jethro.priority.order``."""
        return priority.order(self._load(), now=about.pop("now", None) or self.clock(), **about)

    def propose_for(self, task_id: str, participant_id: str, *, because: str, proposed_by: str | None = None) -> dict:
        """Record a recommendation. This is not acceptance of responsibility."""
        proposed_by = self._as_participant(self._load(), proposed_by)
        return self.relate(
            "proposed_for", task_id, participant_id, reason=because,
            detail={"proposed_by": proposed_by} if proposed_by else None,
        )

    def undertake(self, task_id: str, participant_id: str, *, because: str) -> dict:
        self._reason(because)
        workspace = self._load()
        self._task(workspace, task_id)
        self._require(workspace, "participants", participant_id)
        self._speaking_for(participant_id)
        proposals = [
            rel for rel in workspace["relationships"].values()
            if rel["status"] == "active" and rel["kind"] == "proposed_for"
            and rel["source"] == task_id and rel["target"] == participant_id
        ]
        for rel in proposals:
            rel["status"] = "retired"
        record = {
            "id": new_id("rel"),
            "kind": "undertaken_by",
            "family": "commitment",
            "source": task_id,
            "target": participant_id,
            "structural": False,
            "blocking": False,
            "status": "active",
            "reason": because,
            "detail": {},
            "at": self.clock(),
        }
        workspace["relationships"][record["id"]] = record
        self._event(
            workspace, task_id, "commitment_undertaken", because,
            {"retired_proposals": [rel["id"] for rel in proposals]}, record,
        )
        self._save(workspace)
        return record

    def release(self, task_id: str, participant_id: str, *, because: str) -> dict:
        self._reason(because)
        workspace = self._load()
        self._speaking_for(participant_id)
        found = [
            rel for rel in workspace["relationships"].values()
            if rel["status"] == "active" and rel["kind"] == "undertaken_by"
            and rel["source"] == task_id and rel["target"] == participant_id
        ]
        if not found:
            raise JethroError("commitment.missing", "that participant has not undertaken this task")
        for rel in found:
            rel["status"] = "retired"
        self._event(
            workspace, task_id, "commitment_released", because,
            {"relationship_ids": [rel["id"] for rel in found]}, {"status": "released"},
        )
        self._save(workspace)
        return found[-1]

    def begin(
        self,
        task_id: str,
        participant_id: str,
        *,
        because: str,
        contribution: str | None = None,
        purpose: str | None = None,
        joins: str | None = None,
    ) -> dict:
        """Record that this participant began work.

        Another participant's execution of the same task is a different record.
        A proposal or an inference is not authority to begin. ``joins`` names an
        execution of this task that this one cooperates with. Without it, the
        two are independent. After ``finish``, beginning again is a new execution.
        """
        self._reason(because)
        if contribution is not None and contribution not in CONTRIBUTIONS:
            raise JethroError("contribution.mode", f"contribution must be one of {sorted(CONTRIBUTIONS)}")
        workspace = self._load()
        self._task(workspace, task_id)
        self._speaking_for(participant_id)
        self._require_undertaken(workspace, task_id, participant_id)
        if joins is not None:
            self._execution_of(workspace, task_id, joins)
        current = self._open_execution(workspace, task_id, participant_id)
        if current is not None:
            before = dict(current)
            if joins == current["id"]:
                raise JethroError("execution.joins", "an execution does not join itself")
            current["status"] = "in_progress"
            current["because"] = because
            if joins:
                current["joins"] = joins
            current["at"] = self.clock()
            if contribution:
                current["contribution"] = contribution
            if purpose:
                current["purpose"] = purpose
            record = current
        else:
            now = self.clock()
            record = {
                "id": new_id("exec"),
                "task_id": task_id,
                "participant_id": participant_id,
                "status": "in_progress",
                "contribution": contribution,
                "purpose": purpose,
                "redundancy": None,
                "joins": joins,
                "because": because,
                "began_at": now,
                "at": now,
            }
            self._mark_redundancy(workspace, record)
            workspace["executions"][record["id"]] = record
            before = None
        self._event(workspace, task_id, "execution_begun", because, before, record)
        self._save(workspace)
        return record

    def pause(self, task_id: str, participant_id: str, *, because: str) -> dict:
        return self._move_execution(task_id, participant_id, because=because, expected="in_progress", status="paused")

    def resume(self, task_id: str, participant_id: str, *, because: str) -> dict:
        return self._move_execution(task_id, participant_id, because=because, expected="paused", status="in_progress")

    def finish(self, task_id: str, participant_id: str, *, because: str) -> dict:
        """Record that this participant's work on the task ended. This does not say that the outcome holds."""
        self._reason(because)
        workspace = self._load()
        self._task(workspace, task_id)
        current = self._open_execution(workspace, task_id, participant_id)
        if current is None:
            raise JethroError("execution.missing", f"{participant_id} has no work under way on {task_id}")
        return self._move_execution(
            task_id, participant_id, because=because, expected=current["status"], status="finished",
        )

    def record_process_run(self, task_id: str, run: dict, *, because: str, binding_id: str | None = None) -> dict:
        """Record a process walk. Completion here is not outcome realisation."""
        self._reason(because)
        workspace = self._load()
        self._task(workspace, task_id)
        run_id = new_id("run")
        record = {
            "id": run_id,
            "task_id": task_id,
            "binding_id": binding_id,
            "terminal": run.get("terminal"),
            "steps": run.get("steps") or [],
            "errors": run.get("errors") or [],
            "summary": run.get("terminal"),
            "at": self.clock(),
        }
        workspace["runs"][run_id] = record
        evidence = {
            "id": new_id("rel"),
            "kind": "evidenced_by",
            "family": "realisation",
            "source": task_id,
            "target": run_id,
            "structural": False,
            "blocking": False,
            "status": "active",
            "reason": because,
            "detail": {"kind": "process_run", "establishes_outcome": False, "binding_id": binding_id},
            "at": record["at"],
        }
        workspace["relationships"][evidence["id"]] = evidence
        self._event(workspace, task_id, "process_run_recorded", because, None, record)
        self._save(workspace)
        return record

    def record_result(
        self,
        task_id: str,
        *,
        summary: str,
        because: str,
        execution_ids: list[str] | None = None,
        evidence: list[str] | None = None,
        reported_by: str | None = None,
    ) -> dict:
        """Record what work produced. This does not say that it suffices for anything.

        ``execution_ids`` names the executions it came from: several, when an
        outcome is shared. ``evidence`` names what supports it, wherever that
        is held. A result never changes. A later result is another record.
        """
        self._reason(because)
        workspace = self._load()
        self._task(workspace, task_id)
        result = self._result_in(workspace, task_id, summary, because, execution_ids, evidence, reported_by)
        self._event(workspace, task_id, "result_recorded", because, None, result)
        self._save(workspace)
        return dict(result)

    def record_sufficiency(
        self,
        task_id: str,
        *,
        result_id: str,
        because: str,
        scope: str | None = None,
        participant: str | None = None,
        intent: str | None = None,
        circumstances: list[str] | None = None,
        intents: list[str] | None = None,
        holds_everywhere_because: str | None = None,
        resolves: list[str] | None = None,
    ) -> dict:
        """Judge that a recorded result suffices, and say for what.

        This answers the questions open in that same context. A question asked
        for some other intent or participant stays open. With no intent named,
        the result suffices in general, and for any particular intent it is
        ``uncertain`` whether it does.

        One judgement can cover several intents without being repeated:
        ``intents`` lists them, and ``holds_everywhere_because`` says why the
        result settles all there are. ``resolves`` names the grounds that this
        result answers, when it does not answer every one.
        """
        self._reason(because)
        workspace = self._load()
        self._task(workspace, task_id)
        result = self._require(workspace, "results", result_id)
        if result["task_id"] != task_id:
            raise JethroError("result.task", f"{result_id} is not a result of {task_id}")
        contexts = self._judged_contexts(
            workspace, scope, participant, intent, circumstances, intents, holds_everywhere_because,
        )
        self._known_grounds(workspace, task_id, resolves)
        for scope, context in contexts:
            self._suffice_in(
                workspace, task_id, scope, context, because, result_id=result_id, everywhere=holds_everywhere_because,
                resolves=resolves,
            )
            self._meet_conditions(
                workspace, kind="dependency_realised", ref=task_id, because=because, within=context,
                everywhere=bool(holds_everywhere_because),
            )
        self._save(workspace)
        return self._standing_in(workspace, task_id, contexts[0][1])

    def record_realisation(
        self,
        task_id: str,
        *,
        summary: str,
        because: str,
        scope: str | None = None,
        participant: str | None = None,
        intent: str | None = None,
        circumstances: list[str] | None = None,
        intents: list[str] | None = None,
        holds_everywhere_because: str | None = None,
        resolves: list[str] | None = None,
        execution_ids: list[str] | None = None,
        evidence: list[str] | None = None,
        reported_by: str | None = None,
    ) -> dict:
        """Record a result and judge that it suffices: ``record_result``, then ``record_sufficiency``."""
        self._reason(because)
        with self.batch():
            workspace = self._load()
            self._task(workspace, task_id)
            result = self._result_in(workspace, task_id, summary, because, execution_ids, evidence, reported_by)
            return self.record_sufficiency(
                task_id, result_id=result["id"], because=because, scope=scope, participant=participant,
                intent=intent, circumstances=circumstances, intents=intents,
                holds_everywhere_because=holds_everywhere_because, resolves=resolves,
            )

    def _result_in(self, workspace, task_id, summary, because, execution_ids, evidence, reported_by) -> dict:
        reported_by = self._as_participant(workspace, reported_by)
        for execution_id in execution_ids or []:
            self._execution_of(workspace, task_id, execution_id)
        result = {
            "id": new_id("result"), "task_id": task_id, "summary": summary, "reported_by": reported_by,
            "execution_ids": list(dict.fromkeys(execution_ids or [])), "evidence": _cited(evidence),
            "at": self.clock(),
        }
        workspace["results"][result["id"]] = result
        self._relationship(
            workspace, "evidenced_by", task_id, result["id"], because,
            detail={"kind": "result", "establishes_outcome": False},
        )
        return result

    def add_condition(
        self,
        task_id: str,
        *,
        effect: str,
        scope: str,
        when_kind: str,
        because: str,
        name: str | None = None,
        ref: str | None = None,
        recurring: bool = False,
    ) -> dict:
        self._reason(because)
        if effect not in {"become_pertinent", "reopen", "become_unnecessary"}:
            raise JethroError("condition.effect", "unsupported condition effect")
        workspace = self._load()
        self._task(workspace, task_id)
        self._scope(workspace, scope)
        record = {
            "id": new_id("cond"),
            "task_id": task_id,
            "effect": effect,
            "scope": scope,
            "when": {"kind": when_kind, "name": name, "ref": ref},
            "status": "waiting",
            "recurring": bool(recurring),
            "occurrences": 0,
            "because": because,
            "at": self.clock(),
        }
        workspace["conditions"][record["id"]] = record
        kind = "becomes_pertinent_when" if effect != "reopen" else "reopens_when"
        if effect == "become_unnecessary":
            kind = "becomes_pertinent_when"
        rel = {
            "id": new_id("rel"),
            "kind": kind,
            "family": "pertinence",
            "source": task_id,
            "target": record["id"],
            "structural": False,
            "blocking": False,
            "status": "active",
            "reason": because,
            "detail": {"effect": effect, "when": record["when"]},
            "at": record["at"],
        }
        workspace["relationships"][rel["id"]] = rel
        self._event(workspace, task_id, "condition_added", because, None, record)
        self._save(workspace)
        return record

    def apply_event(
        self,
        *,
        kind: str,
        because: str,
        name: str | None = None,
        ref: str | None = None,
        delivery_id: str | None = None,
    ) -> list[dict]:
        """Apply an event once per delivery id.

        A repeated delivery returns the earlier effect and does not record a
        second pertinence change, commitment or task. A recurring condition
        can fire again under a new delivery id.
        """
        self._reason(because)
        if delivery_id is not None:
            check_id(delivery_id)
        workspace = self._load()
        request = {"kind": kind, "name": name, "ref": ref}
        earlier = self._delivered(workspace, delivery_id, request)
        if earlier is not None:
            if "matched" not in earlier:
                raise JethroError("delivery.conflict", f"{delivery_id} was already delivered with other content")
            return list(earlier["matched"])
        matched = self._meet_conditions(workspace, kind=kind, because=because, name=name, ref=ref)
        if delivery_id:
            workspace["deliveries"][delivery_id] = {
                "id": delivery_id,
                "request": request,
                "matched": [dict(row) for row in matched],
                "at": self.clock(),
            }
        self._save(workspace)
        return matched

    def cancel_condition(self, condition_id: str, *, because: str) -> dict:
        self._reason(because)
        workspace = self._load()
        condition = workspace["conditions"].get(condition_id)
        if condition is None:
            raise JethroError("condition.missing", condition_id)
        condition["status"] = "cancelled"
        for rel in workspace["relationships"].values():
            if rel["target"] == condition_id and rel["status"] == "active":
                rel["status"] = "retired"
        self._event(workspace, condition["task_id"], "condition_cancelled", because, None, condition)
        self._save(workspace)
        return condition

    def realisation(
        self,
        task_id: str,
        *,
        participant: str | None = None,
        intent: str | None = None,
        circumstances: list[str] | None = None,
    ) -> dict:
        """The task's realisation: its standing in this context, its evidence and its history.

        ``status`` answers the context asked about. ``recorded_status`` is the
        standing recorded for no particular context, and ``in_context`` holds
        each one recorded for a particular context.
        """
        workspace = self._load()
        self._task(workspace, task_id)
        rows = standings(workspace, task_id)
        return {
            **(rows[0] if rows else {}),
            "id": standing_id(task_id),
            "task_id": task_id,
            "status": outcome_standing(
                workspace, task_id, participant=participant, intent=intent, circumstances=circumstances,
            ),
            "recorded_status": rows[0]["status"] if rows else "open",
            "in_context": [dict(row) for row in rows[1:]],
            "evidence_ids": evidence_ids(workspace, task_id),
            "history": outcome_history(workspace, task_id),
        }

    def reopen(
        self,
        task_id: str,
        *,
        because: str,
        scope: str | None = None,
        participant: str | None = None,
        intent: str | None = None,
        circumstances: list[str] | None = None,
        evidence: list[str] | None = None,
    ) -> dict:
        """Take the same task up again. The historical realisation stays recorded.

        This is ``reconsider`` and, in addition, the task is pertinent again in
        that context. With no context, its recorded standing changes too.
        """
        self._reason(because)
        workspace = self._load()
        scope, context = self._reconsideration_context(
            workspace, task_id, scope, participant, intent, circumstances,
        )
        self._set_pertinence_in(
            workspace, task_id, scope=scope, context=context, status="pertinent", because=because,
            basis="stated", evidence=evidence,
        )
        self._reconsider_in(workspace, {"task_id": task_id}, because, scope, context, evidence, reopened=True)
        self._save(workspace)
        return self._standing_in(workspace, task_id, context)

    def reconsider(
        self,
        task_id: str,
        *,
        because: str,
        scope: str | None = None,
        participant: str | None = None,
        intent: str | None = None,
        circumstances: list[str] | None = None,
        evidence: list[str] | None = None,
        aspects: list[str] | None = None,
        changed_understanding: str | None = None,
        restates: str | None = None,
        delivery_id: str | None = None,
    ) -> list[dict]:
        """Changed evidence makes it pertinent to ask whether a realisation still suffices.

        Nothing is invalidated and no task is created. The task, and every
        realised task that relies on it, gets a notice that names the reasons,
        the evidence, the context and how it was reached. The notices that are
        open for this origin and context are returned. ``via`` is the last part
        of the path; the navigation card has the whole path.

        Further evidence joins the open notices, whatever the wording. Evidence
        that was already given asks nothing new, in the same words or in others:
        the other words are kept as a restatement. Jethro does not read them, so
        whoever understands them can say otherwise. ``changed_understanding``
        says why the same evidence now means something else, and that asks.
        ``restates`` names an earlier ground that this only words differently.

        ``aspects`` names what part of the outcome is in question. Tasks that
        said they rely only on other parts are not asked about.
        """
        self._reason(because)
        workspace = self._load()
        scope, context = self._reconsideration_context(
            workspace, task_id, scope, participant, intent, circumstances,
        )
        notices, _ = self._ask_again(
            workspace, {"task_id": task_id}, because, scope, context, evidence, delivery_id, aspects=aspects,
            changed_understanding=changed_understanding, restates=restates,
        )
        return notices

    def _delivered(self, workspace, delivery_id: str | None, request: dict) -> dict | None:
        """The earlier delivery with this id. The same id for something else is a fault, not a repeat."""
        if delivery_id is None:
            return None
        check_id(delivery_id)
        earlier = workspace["deliveries"].get(delivery_id)
        held = {} if earlier is None else earlier.get("request") or {}
        # 0.4 kept fewer particulars of a request. What it did keep has to match.
        if any(
            _origin_named(workspace, request.get(key)) != _origin_named(workspace, value) if key == "origin"
            else request.get(key) != value
            for key, value in held.items()
        ):
            raise JethroError("delivery.conflict", f"{delivery_id} was already delivered with other content")
        return earlier

    def confirm(
        self,
        task_id: str,
        *,
        because: str,
        scope: str | None = None,
        participant: str | None = None,
        intent: str | None = None,
        circumstances: list[str] | None = None,
        intents: list[str] | None = None,
        holds_everywhere_because: str | None = None,
        resolves: list[str] | None = None,
    ) -> dict:
        """After reconsidering, the existing realisation still suffices in this context.

        A question asked in general can be confirmed for one intent. It then
        stays open for the others. With no context, only questions asked in
        general are settled, unless ``holds_everywhere_because`` says why the
        result settles the particular ones too.

        ``resolves`` names the grounds that were looked into, when others remain.
        The result is then still in question on those others.

        Tasks that were being reconsidered on the same ground, and only by way
        of this one, no longer need to be, so that part of their notice is
        withdrawn. What they are asked on another ground, or by another path,
        stays open.
        """
        self._reason(because)
        workspace = self._load()
        self._task(workspace, task_id)
        contexts = self._judged_contexts(
            workspace, scope, participant, intent, circumstances, intents, holds_everywhere_because,
        )
        self._known_grounds(workspace, task_id, resolves)
        for scope, context in contexts:
            self._confirm_in(workspace, task_id, scope, context, because, holds_everywhere_because, resolves)
        self._save(workspace)
        return self._standing_in(workspace, task_id, contexts[0][1])

    def _confirm_in(self, workspace, task_id, scope, context, because, everywhere, resolves) -> None:
        open_ = self._open_reconsiderations(workspace, task_id)
        rows = standings(workspace, task_id)
        asked = self._asked(workspace, task_id, context, everywhere, resolves)
        reopened = bool(rows) and rows[0]["status"] == "under_reconsideration" and is_unconstrained(context)
        if not asked and not reopened:
            elsewhere = ", ".join(sorted({note["scope"] for note in open_}))
            raise JethroError(
                "reconsideration.missing",
                f"{task_id} is not being reconsidered in that context" + (f"; it is in: {elsewhere}" if open_ else ""),
            )
        standing = [row for row in rows if row["realised_count"] and applies(row["context"], **context)]
        if not standing:
            raise JethroError(
                "outcome.not_realised", "no result was judged sufficient in that context; record_sufficiency can say so",
            )
        relied_on = max(standing, key=lambda row: len([value for value in row["context"].values() if value]))
        settled = [(note["episode"], [ground["position"] for ground in grounds]) for note, grounds in asked]
        self._suffice_in(
            workspace, task_id, scope, context, because, result_id=relied_on["evidence_id"],
            everywhere=everywhere, confirmed=True, resolves=resolves,
        )
        for episode, positions in settled:
            self._withdraw_unreached(workspace, episode, positions, because, scope, context, everywhere)

    def succeed(self, task_id: str, statement: str, *, because: str, successor_id: str | None = None, basis: str = "stated") -> dict:
        """A new task arising from one that was undertaken. The earlier task stays."""
        self._reason(because)
        with self.batch():
            workspace = self._load()
            self._task(workspace, task_id)
            successor = self._add_task_in(workspace, statement, task_id=successor_id, basis=basis, origin=because)
            self._relationship(workspace, "succeeds", successor["id"], task_id, because)
            self._event(workspace, successor["id"], "successor_created", because, {"task_id": task_id}, successor)
            self._event(workspace, task_id, "successor_recorded", because, None, {"successor_id": successor["id"]})
        return successor

    def supersede(self, task_id: str, *, because: str, successor_id: str | None = None) -> dict:
        self._reason(because)
        workspace = self._load()
        self._task(workspace, task_id)
        if successor_id:
            self._task(workspace, successor_id)
            self._relationship(workspace, "succeeds", successor_id, task_id, because)
        row = self._set_outcome(workspace, task_id, "superseded", because)
        self._close_reconsiderations(
            workspace, self._open_reconsiderations(workspace, task_id), "withdrawn", because,
        )
        self._save(workspace)
        return dict(row)

    def define_recurrence(self, recurrence_id: str, statement: str, *, because: str) -> dict:
        self._reason(because)
        check_id(recurrence_id)
        if not statement.strip():
            raise JethroError("task.statement", "a recurring task needs a statement")
        workspace = self._load()
        if recurrence_id in workspace["recurrences"]:
            raise JethroError("record.exists", recurrence_id)
        record = {
            "id": recurrence_id,
            "statement": statement,
            "because": because,
            "status": "active",
            "at": self.clock(),
        }
        workspace["recurrences"][recurrence_id] = record
        self._event(workspace, None, "recurrence_defined", because, None, record)
        self._save(workspace)
        return record

    def spawn_instance(self, recurrence_id: str, *, because: str, task_id: str | None = None) -> dict:
        """A new task identity from a reusable definition. It does not reopen an earlier instance."""
        self._reason(because)
        with self.batch():
            workspace = self._load()
            recurrence = workspace["recurrences"].get(recurrence_id)
            if recurrence is None or recurrence["status"] != "active":
                raise JethroError("record.missing", recurrence_id)
            task = self._add_task_in(
                workspace, recurrence["statement"], task_id=task_id, basis="stated", origin=because,
            )
            self._relationship(workspace, "instance_of", task["id"], recurrence_id, because)
            self._event(workspace, task["id"], "recurrence_spawned", because, {"recurrence_id": recurrence_id}, task)
        return task

    def contribute(self, task_id: str, participant_id: str, mode: str, *, because: str, purpose: str | None = None) -> dict:
        """Record a contribution without creating a second task identity."""
        self._reason(because)
        if mode not in CONTRIBUTIONS:
            raise JethroError("contribution.mode", f"contribution must be one of {sorted(CONTRIBUTIONS)}")
        return self.relate(
            "contributes_as", task_id, participant_id, reason=because,
            detail={"mode": mode, "purpose": purpose},
        )

    def delegate(self, task_id: str, participant_id: str, statement: str, *, because: str, task_id_for_part: str | None = None) -> dict:
        """A delegated part is its own task. The parent task keeps its identity."""
        self._reason(because)
        with self.batch():
            workspace = self._load()
            self._task(workspace, task_id)
            self._require(workspace, "participants", participant_id)
            part = self._add_task_in(workspace, statement, task_id=task_id_for_part, basis="stated", origin=because)
            self._relationship(workspace, "part_of", part["id"], task_id, because, detail={"delegation": True})
            self._relationship(
                workspace, "contributes_as", task_id, participant_id, because,
                detail={"mode": "delegated", "part": part["id"]},
            )
            self._save(workspace)
            # undertake uses its own load. Inside the batch it shares the workspace.
            self.undertake(part["id"], participant_id, because=because)
        return part

    def store_definition(self, definition: dict) -> dict:
        workspace = self._load()
        definition_id = definition["content_sha256"]
        check_id("p" + definition_id[:16])  # sha is hex; the stored key is the sha itself, checked below
        if not definition_id or any(ch not in "0123456789abcdef" for ch in definition_id):
            raise JethroError("process.identity", "definition id must be a sha256 hex digest")
        workspace["definitions"][definition_id] = definition
        self._save(workspace)
        return definition

    def bind_process(
        self,
        task_id: str,
        definition: dict,
        *,
        mode: str,
        reason: str,
        steps: list[str] | None = None,
        instance_id: str | None = None,
    ) -> dict:
        self._reason(reason)
        if mode not in {"process", "step", "steps", "instance"}:
            raise JethroError("process.mode", "mode must be process, step, steps or instance")
        if mode == "step" and (not steps or len(steps) != 1):
            raise JethroError("process.steps", "step mode needs exactly one step name or id")
        if mode == "steps" and (not steps or len(steps) < 2):
            raise JethroError("process.steps", "steps mode needs at least two steps")
        if mode == "instance" and not instance_id:
            raise JethroError("process.instance", "an instance binding needs an instance id")
        known = {step["id"] for step in definition.get("steps") or []}
        known.update(step["name"] for step in definition.get("steps") or [] if step.get("name"))
        for step in steps or []:
            if step not in known:
                raise JethroError("process.step_missing", f"{step} is not a step of this definition")
        with self.batch():
            self.store_definition(definition)
            return self.relate(
                "realised_by",
                task_id,
                definition["content_sha256"],
                reason=reason,
                detail={
                    "mode": mode,
                    "steps": list(steps or []),
                    "instance_id": instance_id,
                    "plan_id": definition.get("plan_id"),
                    "plan_revision": definition.get("plan_revision"),
                    "process_name": definition.get("process_name"),
                },
            )

    def rebind_process(self, task_id: str, definition: dict, *, reason: str, **kwargs) -> dict:
        """Replace a process binding only after the new one is valid.

        Validation happens before the current binding is retired. The retirement
        and the new binding are one save. A failure leaves the previous binding.
        """
        self._reason(reason)
        mode = kwargs.get("mode")
        if mode is None:
            raise JethroError("process.mode", "mode must be process, step, steps or instance")
        self._check_binding(definition, mode=mode, steps=kwargs.get("steps"), instance_id=kwargs.get("instance_id"))
        with self.batch():
            workspace = self._load()
            self._task(workspace, task_id)
            previous = [
                rel for rel in workspace["relationships"].values()
                if rel["status"] == "active" and rel["kind"] == "realised_by" and rel["source"] == task_id
            ]
            for rel in previous:
                rel["status"] = "retired"
            binding = self.bind_process(task_id, definition, reason=reason, **kwargs)
            self._event(
                workspace, task_id, "process_rebound", reason,
                {"bindings": [rel["id"] for rel in previous], "definitions": [rel["target"] for rel in previous]},
                {"binding": binding["id"], "definition": binding["target"]},
            )
        return binding

    def derive_tasks(self, definition: dict, *, reason: str, basis: str = "inferred", intent_id: str | None = None) -> dict[str, str]:
        """Create one task per step and relate them from the accepted structure.

        Conditional, iterative and parallel edges are not copied as depends_on.
        Calling this is optional. A process does not have to become tasks.
        """
        from jethro.deborah_adapter import accepted_edges

        self._reason(reason)
        mapping: dict[str, str] = {}
        with self.batch():
            self.store_definition(definition)
            for step in definition["steps"]:
                label = step["name"] or step["id"]
                task = self.add_task(
                    step["action"], basis=basis, origin=reason, source=definition.get("source_label") or "",
                )
                mapping[step["id"]] = task["id"]
                if step.get("name"):
                    mapping[step["name"]] = task["id"]
                self.bind_process(task["id"], definition, mode="step", steps=[label], reason=reason)
                if intent_id:
                    self.relate("serves_intent", task["id"], intent_id, reason=reason)
            for edge in accepted_edges(definition):
                source = mapping.get(edge["source"])
                target = mapping.get(edge["target"])
                if source and target and source != target:
                    self.relate(edge["kind"], source, target, reason=reason, detail=edge.get("detail") or {})
        return mapping

    def dependencies(self, task_id: str) -> list[dict]:
        workspace = self._load()
        self._task(workspace, task_id)
        return blocking_dependencies(workspace, task_id)

    def traverse(self, task_id: str, *, kind: str | None = None, direction: str = "out") -> list[dict]:
        if direction not in {"out", "in", "both"}:
            raise JethroError("relation.direction", "direction must be out, in or both")
        workspace = self._load()
        self._task(workspace, task_id)
        found = []
        for rel in workspace["relationships"].values():
            if rel["status"] != "active":
                continue
            if kind and rel["kind"] != kind:
                continue
            if direction in {"out", "both"} and rel["source"] == task_id:
                found.append(rel)
            elif direction in {"in", "both"} and rel["target"] == task_id:
                found.append(rel)
        return found

    def history(self, task_id: str, *, limit: int | None = None, offset: int = 0) -> list[dict]:
        """Events for one task, oldest first. ``limit`` and ``offset`` take a page."""
        if offset < 0 or (limit is not None and limit < 1):
            raise JethroError("history.page", "limit must be at least 1 and offset at least 0")
        workspace = self._load()
        self._task(workspace, task_id)
        found = [event for event in workspace["events"] if event.get("task_id") == task_id]
        return found[offset:] if limit is None else found[offset:offset + limit]

    def get_task(self, task_id: str) -> dict:
        return self._task(self._load(), task_id)

    def project(self, view: str, **kwargs) -> dict:
        return project(self._load(), view, **kwargs)

    def navigate(self, task_id: str, **context) -> dict:
        """The navigation card. ``context`` is participant, intent, circumstances and history_limit."""
        return card(self._load(), task_id, **context)

    def compare(self, task_ids: list[str], **context) -> dict:
        """What bears on the relative priority of these tasks. It does not rank them."""
        return compare(self._load(), task_ids, **context)

    def explain(self, task_id: str, **context) -> dict:
        """Why the task exists, for whom, what is happening, and what a change might affect."""
        return explanation(self._load(), task_id, **context)

    def _meet_conditions(
        self, workspace, *, kind, because, name=None, ref=None, within=None, everywhere=False,
    ) -> list[dict]:
        matched = []
        effect_status = {
            "become_pertinent": "pertinent",
            "reopen": "pertinent",
            "become_unnecessary": "unnecessary",
        }
        for condition in workspace["conditions"].values():
            if condition["status"] != "waiting":
                continue
            when = condition["when"]
            if when["kind"] != kind:
                continue
            if when.get("name") and when["name"] != name:
                continue
            if when.get("ref") and when["ref"] != ref:
                continue
            if not self._condition_relationship_active(workspace, condition["id"]):
                continue
            scope, context = self._pertinence_context(workspace, condition["scope"], None, None, None)
            if within is not None and not applies(within, **context):
                continue  # it happened for another intent or participant
            if within is not None and context["intent"] and not (everywhere or within["intent"]):
                continue  # nobody has said that it happened for this intent
            condition["occurrences"] = int(condition.get("occurrences") or 0) + 1
            if condition.get("recurring"):
                condition["status"] = "waiting"
            else:
                condition["status"] = "met"
            status = effect_status[condition["effect"]]
            self._event(
                workspace, condition["task_id"], "condition_met", because,
                {"condition": condition["id"]}, {"status": status, "scope": scope},
            )
            self._set_pertinence_in(
                workspace, condition["task_id"], scope=scope, context=context, status=status,
                because=because, basis="stated",
            )
            if condition["effect"] == "reopen" and concluded(workspace, condition["task_id"], context):
                self._reconsider_in(
                    workspace, {"task_id": condition["task_id"]}, because, scope, context, None, reopened=True,
                )
            matched.append(condition)
        return matched

    def _load(self) -> dict[str, Any]:
        if self._pending is not None:
            return self._pending
        return self.store.borrow()

    def _save(self, workspace: dict[str, Any]) -> None:
        if self._pending is None:
            self.store.save(workspace)

    @contextmanager
    def batch(self) -> Iterator[None]:
        """Several operations as one saved change.

        They see each other's effects. If one raises, or the save is refused,
        none of them is kept. A batch inside a batch joins the outer one.
        """
        if self._pending is not None:
            yield
            return
        with self.store.hold() as workspace:
            self._pending = workspace
            try:
                yield
                self.store.save(workspace)
            finally:
                self._pending = None

    def _add_task_in(
        self,
        workspace: dict,
        statement: str,
        *,
        task_id: str | None,
        basis: str,
        origin: str,
        source: str = "",
        projected_by: str | None = None,
    ) -> dict:
        if basis not in BASES:
            raise JethroError("task.basis", f"basis must be one of {sorted(BASES)}")
        if not statement.strip():
            raise JethroError("task.statement", "a task needs a statement")
        task_id = check_id(task_id) if task_id else new_id("task")
        if task_id in workspace["tasks"]:
            raise JethroError("task.exists", task_id)
        now = self.clock()
        task = {
            "id": task_id,
            "statement": statement,
            "revision": 1,
            "basis": basis,
            "origin": {"note": origin, "source": source, **({"projected_by": projected_by} if projected_by else {})},
            "created_at": now,
            "updated_at": now,
        }
        workspace["tasks"][task_id] = task
        self._event(workspace, task_id, "task_created", origin or f"task recorded ({basis})", None, task)
        return task

    def _relationship(
        self,
        workspace: dict,
        kind: str,
        source: str,
        target: str,
        reason: str,
        *,
        blocking: bool | None = None,
        detail: dict | None = None,
        family: str | None = None,
        structural: bool | None = None,
    ) -> dict:
        spec = RELATION_KINDS.get(kind)
        if spec is None:
            raise JethroError("relation.kind", f"unknown relationship {kind}")
        default_family, default_structural, default_blocking = spec
        if blocking is None:
            blocking = default_blocking
        record = {
            "id": new_id("rel"),
            "kind": kind,
            "family": family or default_family,
            "source": source,
            "target": target,
            "structural": default_structural if structural is None else structural,
            "blocking": blocking,
            "status": "active",
            "reason": reason,
            "detail": dict(detail or {}),
            "at": self.clock(),
        }
        self._endpoint(workspace, kind, "source", source)
        self._endpoint(workspace, kind, "target", target)
        workspace["relationships"][record["id"]] = record
        return record

    def _record_new_cycle(self, workspace: dict, relationship: dict, reason: str) -> None:
        cycle = cycle_through(workspace, relationship)
        if cycle is None:
            return
        dissonance = {
            "id": new_id("dissonance"),
            "kind": "blocking_cycle",
            "path": cycle["path"],
            "relationship_ids": cycle["relationship_ids"],
            "status": "unresolved",
            "reason": reason,
            "at": self.clock(),
        }
        workspace["dissonances"][dissonance["id"]] = dissonance
        self._event(workspace, cycle["path"][0], "dependency_dissonance", reason, None, dissonance)

    def _require_undertaken(self, workspace: dict, task_id: str, participant_id: str) -> None:
        undertaken = any(
            rel["status"] == "active" and rel["kind"] == "undertaken_by"
            and rel["source"] == task_id and rel["target"] == participant_id
            for rel in workspace["relationships"].values()
        )
        if not undertaken:
            raise JethroError(
                "authority.not_undertaken",
                "a recommendation or an inference is not acceptance of responsibility",
            )

    def _open_execution(self, workspace: dict, task_id: str, participant_id: str) -> dict | None:
        found = [
            row for row in workspace["executions"].values()
            if row.get("task_id") == task_id and row.get("participant_id") == participant_id
            and row.get("status") in {"in_progress", "paused"}
        ]
        return found[-1] if found else None

    def _move_execution(self, task_id: str, participant_id: str, *, because: str, expected: str, status: str) -> dict:
        self._reason(because)
        workspace = self._load()
        self._task(workspace, task_id)
        self._speaking_for(participant_id)
        current = self._open_execution(workspace, task_id, participant_id)
        if current is None or current["status"] != expected:
            raise JethroError("execution.missing", f"no {expected} execution for {participant_id}")
        before = dict(current)
        current["status"] = status
        current["because"] = because
        current["at"] = self.clock()
        self._event(workspace, task_id, "execution_changed", because, before, current)
        self._save(workspace)
        return current

    def _mark_redundancy(self, workspace: dict, record: dict) -> None:
        if record.get("purpose") == "intentional_repetition":
            return
        if record.get("contribution") in {"verification", "collaborative"}:
            return
        others = [
            row for row in workspace["executions"].values()
            if row.get("task_id") == record["task_id"] and row.get("participant_id") != record["participant_id"]
            and row.get("status") in {"in_progress", "paused"}
        ]
        together = cooperating(workspace, record)
        others = [
            row for row in others
            if row["id"] not in together and row.get("purpose") != "intentional_repetition"
            and row.get("contribution") not in {"verification", "collaborative"}
        ]
        if not others:
            return
        record["redundancy"] = "unintentional"
        for other in others:
            other["redundancy"] = "unintentional"

    def _execution_of(self, workspace: dict, task_id: str, execution_id: str) -> dict:
        row = self._require(workspace, "executions", execution_id)
        if row["task_id"] != task_id:
            raise JethroError("execution.task", f"{execution_id} is not an execution of {task_id}")
        return row

    def _speaking_for(self, participant_id: str) -> None:
        """A bound caller commits, works and reports only as itself, or for someone who allows it."""
        if self.caller is not None and not self.caller.speaks_for(participant_id):
            raise JethroError(
                "authority.caller",
                f"{self.caller.participant_id} does not speak for {participant_id}; propose the task to them instead",
            )

    def _as_participant(self, workspace: dict, participant_id: str | None) -> str | None:
        """The participant named, or else the caller. A bound caller names only who it speaks for."""
        if participant_id is None:
            caller = self.caller and self.caller.participant_id
            return caller if caller in workspace["participants"] else None
        self._require(workspace, "participants", participant_id)
        self._speaking_for(participant_id)
        return participant_id

    def _pertinence_context(self, workspace, scope, participant, intent, circumstances):
        named = list(circumstances or [])
        structured = participant is not None or intent is not None or bool(named)
        if scope is not None and not structured:
            self._scope(workspace, scope)
            if scope == "*":
                context = {"participant": None, "intent": None, "circumstances": []}
            elif scope in workspace["participants"]:
                context = {"participant": scope, "intent": None, "circumstances": []}
            else:
                context = {"participant": None, "intent": scope, "circumstances": []}
            return scope, context
        if participant:
            self._require(workspace, "participants", participant)
        if intent:
            self._require(workspace, "intents", intent)
        for circumstance_id in named:
            self._require(workspace, "circumstances", circumstance_id)
        context = {
            "participant": participant,
            "intent": intent,
            "circumstances": sorted(named),
        }
        if scope is not None and scope != canonical_scope(context):
            raise JethroError("scope.mismatch", "the scope string does not match the context")
        return canonical_scope(context), context

    def _set_pertinence_in(
        self, workspace, task_id, *, scope, context, status, because, basis, evidence=None,
    ) -> dict:
        previous = [
            row for row in workspace["pertinences"].values()
            if row["active"] and row["task_id"] == task_id and row["scope"] == scope
        ]
        for row in previous:
            row["active"] = False
        record = {
            "id": new_id("pert"),
            "task_id": task_id,
            "scope": scope,
            "context": context,
            "status": status,
            "because": because,
            "basis": basis,
            "respects": {},
            "degree": None,
            "evidence": list(evidence or []),
            "active": True,
            "at": self.clock(),
        }
        workspace["pertinences"][record["id"]] = record
        self._event(workspace, task_id, "pertinence_changed", because, previous[-1] if previous else None, record)
        return record

    def _respects(self, respects: dict | None) -> dict:
        if not respects:
            return {}
        if not isinstance(respects, dict):
            raise JethroError("pertinence.respect", "respects are qualitative phrases")
        cleaned = {}
        for key, value in respects.items():
            if key not in RESPECTS:
                raise JethroError("pertinence.respect", f"unknown respect {key}")
            if not isinstance(value, str) or not value.strip():
                raise JethroError("pertinence.respect", "a respect is a phrase, not a score")
            cleaned[key] = value
        return cleaned

    def _degree(self, degree):
        if degree is None:
            return None
        if isinstance(degree, bool) or isinstance(degree, (int, float)) or not isinstance(degree, str) or not degree.strip():
            raise JethroError("pertinence.degree", "degree is a qualitative phrase, not a number")
        return degree

    def _set_outcome(
        self, workspace, task_id, status, because, *, scope="*", context=None, evidence_id=None,
        confirmed=False, everywhere=None,
    ) -> dict:
        """Change the current standing in one context. The event is the historical record of the change."""
        if task_id not in workspace["realisations"]:
            workspace["realisations"][task_id] = self._blank_standing(task_id, "*", no_context())
        row = whole = workspace["realisations"][task_id]
        if scope != "*":
            record_id = contextual_id(task_id, scope)
            if record_id not in workspace["realisations"]:
                workspace["realisations"][record_id] = self._blank_standing(task_id, scope, context)
                whole["contextual"].append(record_id)
            row = workspace["realisations"][record_id]
        before = {"id": row["id"], "status": row["status"]} if row["at"] else None
        kind = "outcome_changed"
        if confirmed:
            kind = "outcome_confirmed"
        elif status == "realised":
            kind = "outcome_realised"
        if status == "realised" and (not confirmed or not row["realised_count"]):
            row["realised_count"] += 1
        if evidence_id:
            row["evidence_id"] = evidence_id
        everywhere = everywhere or (row["holds_everywhere_because"] if confirmed or status != "realised" else None)
        event = self._event(workspace, task_id, kind, because, before, {
            "id": row["id"], "task_id": task_id, "status": status, "evidence_id": row["evidence_id"],
            **({"scope": scope} if scope != "*" else {}),
            **({"holds_everywhere_because": everywhere} if everywhere else {}),
        })
        row.update({"status": status, "because": because, "at": event["at"], "holds_everywhere_because": everywhere})
        return row

    @staticmethod
    def _blank_standing(task_id: str, scope: str, context: dict) -> dict:
        return {
            "id": contextual_id(task_id, scope), "task_id": task_id, "scope": scope, "context": context,
            "contextual": [], "status": "open", "because": "", "at": None, "evidence_id": None,
            "realised_count": 0, "holds_everywhere_because": None,
        }

    def _suffice_in(
        self, workspace, task_id, scope, context, because, *, result_id, everywhere, confirmed=False, resolves=None,
    ) -> None:
        """One result suffices in one context. Settle what was asked there, and nothing that was asked elsewhere."""
        rows = standings(workspace, task_id)
        if scope != "*" and rows and rows[0]["status"] == "superseded":
            raise JethroError("outcome.superseded", f"{task_id} has been superseded")
        # A result has one such relationship, and it is nearly always among the last recorded.
        for rel in reversed(workspace["relationships"].values()):
            if rel["kind"] == "evidenced_by" and rel["target"] == result_id and rel["source"] == task_id:
                if not rel["detail"].get("establishes_outcome"):
                    rel["detail"]["establishes_outcome"] = True
                break
        asked = self._asked(workspace, task_id, context, everywhere, resolves)
        left = confirmed and resolves is not None and any(
            len(grounds) < len(unsettled(workspace, note, **(note["context"] if everywhere else context)))
            for note, grounds in self._asked(workspace, task_id, context, everywhere, resolves, all_=True)
        )
        if not left:  # with other grounds still open, nobody has yet said that the result suffices
            self._set_outcome(
                workspace, task_id, "realised", because, scope=scope, context=context, evidence_id=result_id,
                confirmed=confirmed, everywhere=everywhere,
            )
        for note, grounds in asked:
            self._answer(
                workspace, note, None if resolves is None else [ground["position"] for ground in grounds],
                "confirmed" if confirmed else "answered", because, scope, context, everywhere,
                None if confirmed else result_id,
            )

    def _asked(self, workspace, task_id, context, everywhere, resolves=None, *, all_=False) -> list[tuple[dict, list]]:
        """The open notices that a judgement in this context answers, each with the grounds it answers."""
        by_episode, found = grounds_by_episode(workspace), []
        for note in self._open_reconsiderations(workspace, task_id):
            if not everywhere and not applies(note["context"], **context):
                continue
            here = note["context"] if everywhere else context
            grounds = [
                ground for ground in unsettled(workspace, note, **here, by_episode=by_episode)
                if resolves is None or ground["id"] in resolves
            ] if not (everywhere and resolves is None) else grounds_of(note, by_episode)
            if grounds or all_:
                found.append((note, grounds))
        return found

    def _known_grounds(self, workspace, task_id, resolves) -> None:
        """What is said to be resolved is something this task is being asked."""
        if resolves is None:
            return
        by_episode = grounds_by_episode(workspace)
        held = {
            ground["id"] for note in self._open_reconsiderations(workspace, task_id)
            for ground in grounds_of(note, by_episode)
        }
        if isinstance(resolves, str) or not resolves or set(resolves) - held:
            raise JethroError("reconsideration.ground", f"resolves lists grounds that are open for {task_id}: {sorted(held)}")

    def _answer(
        self, workspace, note, only, how, because, scope, context, everywhere=None, result_id=None,
    ) -> None:
        """Keep an answer to a question, for one context and on the grounds named. Close it when nothing is left."""
        by_episode = grounds_by_episode(workspace)
        latest = grounds_of(note, by_episode)[-1]["position"]
        kept = [row for row in note["settlements"] if only is not None or row["scope"] != scope]
        note["settlements"] = [*kept, {
            "scope": scope, "context": context, "status": how, "because": because, "result_id": result_id,
            "through_ground": latest, "only": only, "holds_everywhere_because": everywhere, "at": self.clock(),
        }]
        after = {
            "scope": note["scope"], "origin_task_id": note["origin_task_id"],
            "origin_reference_id": note["origin_reference_id"],
        }
        if not self._fully_answered(workspace, note, by_episode):
            self._event(
                workspace, note["task_id"], "reconsideration_settled_in_context", because, None,
                {"id": note["id"], "status": how, **after, "scope": scope},
            )
            return
        note.update({"status": how, "closed_because": because, "closed_at": self.clock(), "through_ground": latest})
        if result_id:
            note["result_id"] = result_id
        self._event(
            workspace, note["task_id"], "reconsideration_closed", because,
            {"id": note["id"], "status": "pertinent"}, {"id": note["id"], "status": how, **after},
        )

    @staticmethod
    def _fully_answered(workspace, note, by_episode) -> bool:
        """Answered where it was asked, and for every intent that has a judgement of its own it put in question."""
        contexts = [note["context"]]
        if not note["context"]["intent"]:
            contexts += [
                {"participant": note["context"]["participant"] or row["context"]["participant"],
                 "intent": row["context"]["intent"],
                 "circumstances": sorted({*note["context"]["circumstances"], *row["context"]["circumstances"]})}
                for row in standings(workspace, note["task_id"])[1:]
                if row["realised_count"] and row["context"]["intent"] and overlaps(row["context"], note["context"])
            ]
        return not any(unsettled(workspace, note, **context, by_episode=by_episode) for context in contexts)

    def _standing_in(self, workspace, task_id: str, context: dict) -> dict:
        return {
            **workspace["realisations"][task_id],
            "status": outcome_standing(workspace, task_id, **context),
        }

    def _sufficiency_context(self, workspace, scope, participant, intent, circumstances, everywhere):
        named = scope not in {None, "*"} or participant is not None or intent is not None or bool(circumstances)
        if everywhere is not None:
            self._reason(everywhere)
            if named:
                raise JethroError("scope.mismatch", "a result that holds everywhere is not recorded for one context")
        return self._pertinence_context(workspace, scope if named else "*", participant, intent, circumstances)

    def _judged_contexts(self, workspace, scope, participant, intent, circumstances, intents, everywhere):
        """The contexts one judgement covers. Several intents need no more than one judgement."""
        if intents is None:
            return [self._sufficiency_context(workspace, scope, participant, intent, circumstances, everywhere)]
        if isinstance(intents, str) or not intents or intent is not None or everywhere is not None or scope is not None:
            raise JethroError(
                "scope.mismatch", "intents lists the intents, instead of intent, scope or holds_everywhere_because",
            )
        return [
            self._pertinence_context(workspace, None, participant, one, circumstances) for one in dict.fromkeys(intents)
        ]

    def _reliance_detail(self, workspace, kind: str, detail: dict | None) -> dict | None:
        """Check what qualifies a reliance: the aspects relied on, and the context in which it holds."""
        if not detail or not {"aspects", "within"} & set(detail):
            return detail
        if kind not in {"depends_on", "enables", "rests_on"}:
            raise JethroError("relation.reliance", "only depends_on, enables and rests_on take aspects or within")
        detail = {**detail, "aspects": _aspects(detail.get("aspects"))}
        within = detail.get("within")
        if within:
            if not isinstance(within, dict) or set(within) - {"participant", "intent", "circumstances"}:
                raise JethroError("relation.reliance", "within names a participant, an intent or circumstances")
            _, context = self._pertinence_context(
                workspace, None, within.get("participant"), within.get("intent"), within.get("circumstances"),
            )
            detail["within"] = None if is_unconstrained(context) else context
        return detail

    def _reconsideration_context(self, workspace, task_id, scope, participant, intent, circumstances):
        self._task(workspace, task_id)
        scope, context = self._sufficiency_context(workspace, scope, participant, intent, circumstances, None)
        rows = standings(workspace, task_id)
        if rows and rows[0]["status"] == "superseded":
            raise JethroError("outcome.superseded", f"{task_id} has been superseded")
        if not concluded(workspace, task_id, context):
            raise JethroError("outcome.not_realised", "reopening requires a realisation to reconsider")
        return scope, context

    def _reconsider_in(
        self, workspace, origin: dict, because, scope, context, evidence, *, reopened, delivery_id=None,
        revision=None, aspects=None, changed_understanding=None, restates=None,
    ) -> tuple[str | None, str | None, str]:
        """Carry the pertinence of reconsideration through the tasks that rely on the origin.

        What was asked, and on what evidence, is a ground. It never changes. One
        origin and context share one episode while any of its notices is open,
        so a further ground joins the notices that are open, without another
        notice, and asks again about a task that was already settled. Returns
        the episode, the new ground if there was one, and what this was:
        ``asked``, ``restated`` or ``repeated``.
        """
        task_id, reference_id = origin.get("task_id"), origin.get("reference_id")
        evidence, aspects = _cited(evidence), _aspects(aspects)
        notes = [
            note for note in workspace["reconsiderations"].values()
            if note["origin_task_id"] == task_id and note["origin_reference_id"] == reference_id
            and note["scope"] == scope
        ]
        episode = next((note["episode"] for note in notes if note["status"] == "pertinent"), None)
        origin_open = any(
            note["status"] == "pertinent" and (reference_id or note["task_id"] == task_id) for note in notes
        )
        asked = [
            ground for ground in workspace["grounds"].values()
            if ground["origin_task_id"] == task_id and ground["origin_reference_id"] == reference_id
            and ground["scope"] == scope
        ]
        if reopened and task_id and is_unconstrained(context):
            row = workspace["realisations"][task_id]
            if row["status"] == "realised":
                self._set_outcome(workspace, task_id, "under_reconsideration", because)
        cited = {evidence_key(item) for item in evidence}
        about = [  # what was already asked about this same change, and about these aspects of it
            ground for ground in asked
            if (revision is None or ground.get("revision") == revision)
            and (not _root(asked, ground).get("aspects") or aspects and set(aspects) <= set(_root(asked, ground)["aspects"]))
        ]
        heard = {evidence_key(item): ground for ground in reversed(about) for item in ground["evidence"]}
        worded = [ground for ground in about if ground["because"] == because]
        exact = worded and cited <= {evidence_key(item) for ground in worded for item in ground["evidence"]} and (
            revision is not None or (evidence and not reopened)
            or (origin_open and any(ground["episode"] == episode for ground in worded))
        )
        if exact and not changed_understanding and restates is None:
            return episode, None, "repeated"
        if restates is not None:
            same = next((ground for ground in asked if ground["id"] == restates), None)
            if same is None or changed_understanding:
                raise JethroError(
                    "reconsideration.ground",
                    "restates names a ground of the same question, and cannot say that the understanding changed",
                )
        elif changed_understanding is not None:
            self._reason(changed_understanding)
            same = None
        else:
            # Whoever knows better says so with changed_understanding. Jethro does not read the words.
            weighed = cited and cited <= set(heard)
            same = None if reopened else (
                heard[next(iter(cited))] if weighed else about[0] if about and revision is not None and not cited else None
            )
        if same is not None:
            same = _root(asked, same)
            if any(
                ground.get("restates") == same["id"] and ground["because"] == because
                and cited <= {evidence_key(item) for item in ground["evidence"]} for ground in asked
            ):
                return episode, None, "repeated"
            ground = {
                "id": new_id("gnd"), "episode": same["episode"], "position": None, "restates": same["id"],
                "origin_task_id": task_id, "origin_reference_id": reference_id, "scope": scope, "context": context,
                "because": because, "evidence": evidence, "revision": revision, "aspects": aspects,
                "delivery_id": delivery_id, "at": self.clock(),
                **({"by": self.caller.record()} if self.caller else {}),
            }
            workspace["grounds"][ground["id"]] = ground
            self._event(workspace, task_id, "reconsideration_restated", because, None, ground)
            return episode, None, "restated"
        fresh = episode is None
        episode = episode or new_id("episode")
        ground = {
            "id": new_id("gnd"), "episode": episode,
            "position": 1 + sum(
                1 for row in workspace["grounds"].values() if row["episode"] == episode and not row.get("restates")
            ),
            "origin_task_id": task_id, "origin_reference_id": reference_id, "scope": scope, "context": context,
            "because": because, "evidence": evidence, "revision": revision, "aspects": aspects,
            "changed_understanding": changed_understanding, "delivery_id": delivery_id, "at": self.clock(),
            **({"by": self.caller.record()} if self.caller else {}),
        }
        workspace["grounds"][ground["id"]] = ground
        self._event(workspace, task_id, "reconsideration_grounds_added", because, None, ground)
        noticed = {note["task_id"]: note for note in notes if note["episode"] == episode}
        root = task_id or reference_id
        network = {
            step["task_id"]: step for step in reliance_network(workspace, root, ground=ground, context=context)
        }
        for held in noticed.values():
            if held["status"] == "pertinent" and held["task_id"] not in network:
                held["not_for"].append(ground["position"])  # this reason does not reach it
        for step in network.values():
            if step["task_id"] == reference_id:
                continue
            held = noticed.get(step["task_id"])
            if held is not None and held["status"] == "pertinent":
                continue
            if not concluded(workspace, step["task_id"], context):
                # Nothing was concluded here that could need another look. It waits as before,
                # and a realised task beyond it still relies on the origin.
                if fresh and step["depth"] == 1:
                    self._event(
                        workspace, step["task_id"], "dependency_reconsidered", because,
                        {"prerequisite": root}, {"scope": scope},
                    )
                continue
            path, relationship_ids, before = [step["task_id"]], [], step
            while before["before"] is not None:
                relationship_ids.insert(0, before["relationship_id"])
                before = network[before["before"]]
                path.insert(0, before["task_id"])
                if before["task_id"] in noticed:
                    break
            after = noticed.get(path[0]) if len(path) > 1 else None
            note = {
                "id": new_id("rcn"),
                "episode": episode,
                "ground_id": ground["id"],
                "from_ground": ground["position"],
                "through_ground": None,
                "not_for": [],
                "after_notice_id": after["id"] if after else None,
                "task_id": step["task_id"],
                "origin_task_id": task_id,
                "origin_reference_id": reference_id,
                "scope": scope,
                "context": context,
                "via": path,
                "via_relationship_ids": relationship_ids,
                "reached_from": step["reached_from"],
                "settlements": [],
                "status": "pertinent",
                "at": self.clock(),
            }
            workspace["reconsiderations"][note["id"]] = note
            noticed[step["task_id"]] = note
            self._event(workspace, step["task_id"], "reconsideration_pertinent", because, None, note)
        return episode, ground["id"], "asked"

    def _open_reconsiderations(self, workspace, task_id: str) -> list[dict]:
        return [
            note for note in workspace["reconsiderations"].values()
            if note["task_id"] == task_id and note["status"] == "pertinent"
        ]

    def _close_reconsiderations(self, workspace, notices, status, because) -> None:
        """Close whole notices, for every context, as when the task itself is superseded."""
        for note in notices:
            self._answer(workspace, note, None, status, because, note["scope"], note["context"], because)

    def _withdraw_unreached(
        self, workspace, episode: str, positions: list[int], because: str, scope, context, everywhere,
    ) -> None:
        """Withdraw each ground from tasks that no unsettled path leads to any more, in the context just settled.

        Each ground is followed on its own. Settling one reason says nothing
        about another, even when both came from the same place.
        """
        by_episode = grounds_by_episode(workspace)
        notes = [note for note in workspace["reconsiderations"].values() if note["episode"] == episode]
        here = notes[0]["context"] if everywhere else context
        origin = notes[0]["origin_task_id"] or notes[0]["origin_reference_id"]
        covered = {note["id"]: {ground["position"] for ground in grounds_of(note, by_episode)} for note in notes}
        waiting = {
            note["id"]: {ground["position"] for ground in unsettled(workspace, note, **here, by_episode=by_episode)}
            for note in notes if note["status"] == "pertinent"
        }
        followed: dict[tuple, set[str]] = {}
        withdrawn: dict[str, list[int]] = {}
        for ground in by_episode[episode]:
            place = ground["position"]
            if place not in positions:
                continue
            asked = [note for note in notes if place in covered[note["id"]]]
            holds = frozenset(
                note["task_id"] for note in asked
                if place not in waiting.get(note["id"], ()) and _confirmed(note, place, here)
            )
            noticed = frozenset(note["task_id"] for note in asked)
            key = (holds, noticed, tuple(ground.get("aspects") or ()), ground.get("revision"))
            if key not in followed:
                followed[key] = {step["task_id"] for step in reliance_network(
                    workspace, origin, stop=holds, ground=ground, context=here, noticed=noticed,
                )}
            for note in asked:
                if note["task_id"] not in followed[key] | holds and place in waiting.get(note["id"], ()):
                    withdrawn.setdefault(note["id"], []).append(place)
        for note_id, places in withdrawn.items():
            whole = waiting[note_id] == set(places)
            self._answer(
                workspace, workspace["reconsiderations"][note_id], None if whole else places, "withdrawn", because,
                scope, context, everywhere,
            )

    def _condition_relationship_active(self, workspace, condition_id: str) -> bool:
        linked = [
            rel for rel in workspace["relationships"].values()
            if rel["target"] == condition_id and rel["kind"] in {"becomes_pertinent_when", "reopens_when"}
        ]
        if not linked:
            return True
        return any(rel["status"] == "active" for rel in linked)

    def _check_binding(self, definition: dict, *, mode: str, steps, instance_id) -> None:
        if mode not in {"process", "step", "steps", "instance"}:
            raise JethroError("process.mode", "mode must be process, step, steps or instance")
        if mode == "step" and (not steps or len(steps) != 1):
            raise JethroError("process.steps", "step mode needs exactly one step name or id")
        if mode == "steps" and (not steps or len(steps) < 2):
            raise JethroError("process.steps", "steps mode needs at least two steps")
        if mode == "instance" and not instance_id:
            raise JethroError("process.instance", "an instance binding needs an instance id")
        definition_id = definition.get("content_sha256")
        if not definition_id or any(ch not in "0123456789abcdef" for ch in definition_id):
            raise JethroError("process.identity", "definition id must be a sha256 hex digest")
        known = {step["id"] for step in definition.get("steps") or []}
        known.update(step["name"] for step in definition.get("steps") or [] if step.get("name"))
        for step in steps or []:
            if step not in known:
                raise JethroError("process.step_missing", f"{step} is not a step of this definition")

    def _add_named(self, record_id: str, collection: str, fields: dict) -> dict:
        check_id(record_id)
        workspace = self._load()
        if record_id in workspace[collection]:
            raise JethroError("record.exists", record_id)
        record = {"id": record_id, **fields}
        workspace[collection][record_id] = record
        self._event(workspace, None, f"{collection[:-1]}_added", f"added {record_id}", None, record)
        self._save(workspace)
        return record

    def _endpoint(self, workspace, kind: str, role: str, value: str) -> None:
        collections = {
            "serves_intent": {"source": "tasks", "target": "intents"},
            "contributes_to_outcome": {"source": "tasks", "target": "outcomes"},
            "proposed_for": {"source": "tasks", "target": "participants"},
            "undertaken_by": {"source": "tasks", "target": "participants"},
            "realised_by": {"source": "tasks", "target": "definitions"},
            "becomes_pertinent_when": {"source": "tasks", "target": "conditions"},
            "reopens_when": {"source": "tasks", "target": "conditions"},
        }
        if kind in collections:
            self._require(workspace, collections[kind][role], value)
            return
        if kind == "evidenced_by":
            if role == "source":
                self._require(workspace, "tasks", value)
            elif value not in workspace["results"] and value not in workspace["runs"]:
                raise JethroError("record.missing", value)
            return
        if kind in {"rests_on", "about", "arises_from"}:
            if role == "source":
                self._require(workspace, "tasks", value)
            elif kind == "arises_from" and value in workspace["circumstances"]:
                return
            else:
                self._require(workspace, "references", value)
            return
        if kind in {"depends_on", "enables", "part_of", "conditional_branch", "iterates_with", "succeeds",
                    "may_be_same_as", "same_as", "distinct_from", "goes_before"}:
            self._require(workspace, "tasks", value)
            return
        if kind == "instance_of":
            if role == "source":
                self._require(workspace, "tasks", value)
            elif value not in workspace["recurrences"]:
                raise JethroError("record.missing", value)
            return
        if kind == "contributes_as":
            if role == "source":
                self._require(workspace, "tasks", value)
            else:
                self._require(workspace, "participants", value)
            return
        raise JethroError("relation.kind", kind)

    def _scope(self, workspace, scope: str) -> None:
        if scope == "*":
            return
        if scope not in workspace["participants"] and scope not in workspace["intents"]:
            raise JethroError("scope.missing", "scope must be *, a participant or an intent")

    def _require(self, workspace, collection: str, record_id: str) -> dict:
        record = workspace[collection].get(record_id)
        if record is None:
            raise JethroError("record.missing", f"{record_id} is not in {collection}")
        return record

    def _task(self, workspace, task_id: str) -> dict:
        return self._require(workspace, "tasks", task_id)

    def _event(self, workspace, task_id, kind, reason, before, after) -> dict:
        event = {
            "id": new_id("event"),
            "at": self.clock(),
            "task_id": task_id,
            "kind": kind,
            "reason": reason,
            "before": _facet(before),
            "after": _facet(after),
        }
        if self.caller is not None:
            event["by"] = self.caller.record()
        workspace["events"].append(event)
        return event

    @staticmethod
    def _reason(reason: str) -> None:
        if not isinstance(reason, str) or not reason.strip():
            raise JethroError("reason.missing", "a change needs a reason")


_FACET_VALUES = (
    "id", "task_id", "participant_id", "origin_task_id", "successor_id", "recurrence_id", "evidence_id",
    "episode", "status", "scope", "source", "target", "kind", "statement", "effect", "contribution",
    "purpose", "condition", "prerequisite", "binding", "definition", "ground_id", "origin_reference_id",
    "holds_everywhere_because", "reported_by", "joins", "authority", "instance", "identifier", "revision",
    "restates", "changed_understanding", "order_known", "source_id",
)
_FACET_REFERENCES = (
    "relationship_ids", "retired_proposals", "bindings", "definitions", "path", "via", "via_relationship_ids",
    "evidence", "execution_ids", "aspects", "could_be", "task_ids",
)


def _facet(value: dict | None) -> dict | None:
    """What an event says about a record: identities, state and wording.

    The record itself, its reasons and its evidence are addressed by those
    identities. Copying them here made every event as large as the history
    before it.
    """
    if value is None:
        return None
    facet = {key: value[key] for key in _FACET_VALUES if key in value and not isinstance(value[key], (dict, list))}
    facet.update({key: list(value[key]) for key in _FACET_REFERENCES if value.get(key)})
    return facet


def _confirmed(note: dict, position: int, context: dict) -> bool:
    """Whether this ground was looked into here and the earlier result was found to hold."""
    if not note["settlements"]:
        return note["status"] == "confirmed"  # closed before 0.5, which kept no separate answer
    return any(
        row["status"] == "confirmed" and applies(row["context"], **context)
        and (position in row["only"] if row["only"] is not None else position <= row["through_ground"])
        for row in note["settlements"]
    )


def _root(grounds: list[dict], ground: dict) -> dict:
    """The ground itself, for one that only words it differently."""
    return next(row for row in grounds if row["id"] == ground["restates"]) if ground.get("restates") else ground


def _aspects(aspects: list[str] | None) -> list[str]:
    if isinstance(aspects, str) or not all(isinstance(item, str) and item.strip() for item in aspects or []):
        raise JethroError("relation.aspects", "aspects is a list of names")
    return sorted(set(aspects or []))


def _origin_named(workspace, origin: dict | None) -> dict | None:
    """Two records of one thing, found to be one by ``state_instance``, are the same origin."""
    held = workspace["references"].get((origin or {}).get("reference_id"))
    return origin if held is None else {"entity": str(ref_of(held))}


def _cited(evidence: list[str] | None) -> list[str]:
    """Identifiers of evidence, each once. A string is not a list of its letters."""
    if isinstance(evidence, str) or not all(isinstance(item, str) and item.strip() for item in evidence or []):
        raise JethroError("evidence.shape", "evidence is a list of identifiers")
    return list({evidence_key(item): item for item in reversed(evidence or [])}.values())[::-1]


def _default_clock() -> str:
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).isoformat()


def ensure_workspace(store: JsonStore) -> dict[str, Any]:
    current = store.load()
    if current.get("schema") != empty_workspace()["schema"]:
        raise JethroError("store.schema", "the store is not a Jethro workspace")
    return current
