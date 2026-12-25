"""Task operations.

The methods record facts. They do not infer new tasks, call a model, or start
work because a recommendation exists.
"""

from __future__ import annotations

from contextlib import contextmanager
from typing import Any, Callable, Iterator

from jethro.errors import JethroError
from jethro.model import (
    BASES,
    CONTRIBUTIONS,
    PERTINENCE_STATUSES,
    RELATION_KINDS,
    RELIANCES,
    RESPECTS,
    canonical_scope,
    check_id,
    empty_workspace,
    new_id,
    standing_id,
)
from jethro.navigation import card, explanation
from jethro.projection import (
    blocking_dependencies,
    cycle_through,
    evidence_ids,
    is_unconstrained,
    outcome_history,
    outcome_standing,
    project,
    reliance_network,
)
from jethro.store import JsonStore

Clock = Callable[[], str]


class Engine:
    def __init__(self, store: JsonStore | None = None, *, clock: Clock | None = None):
        self.store = store or JsonStore()
        self.clock = clock or _default_clock
        self._pending: dict[str, Any] | None = None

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
    ) -> dict:
        if basis not in BASES:
            raise JethroError("task.basis", f"basis must be one of {sorted(BASES)}")
        if not statement.strip():
            raise JethroError("task.statement", "a task needs a statement")
        workspace = self._load()
        task = self._add_task_in(
            workspace, statement, task_id=task_id, basis=basis, origin=origin, source=source,
        )
        self._save(workspace)
        return task

    def revise_statement(self, task_id: str, statement: str, *, reason: str) -> dict:
        self._reason(reason)
        workspace = self._load()
        task = self._task(workspace, task_id)
        before = task["statement"]
        task["statement"] = statement
        task["updated_at"] = self.clock()
        self._event(workspace, task_id, "statement_revised", reason, {"statement": before}, {"statement": statement})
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
        self._reason(reason)
        spec = RELATION_KINDS.get(kind)
        if spec is None:
            raise JethroError("relation.kind", f"unknown relationship {kind}")
        family, structural, default_blocking = spec
        if blocking is None:
            blocking = default_blocking
        elif kind != "enables" or not isinstance(blocking, bool):
            raise JethroError("relation.blocking", "only enables accepts an explicit blocking flag")
        reliance = (detail or {}).get("reliance")
        if reliance is not None and (reliance not in RELIANCES or not blocking):
            raise JethroError("relation.reliance", f"a blocking relationship's reliance is one of {sorted(RELIANCES)}")
        workspace = self._load()
        self._endpoint(workspace, kind, "source", source)
        self._endpoint(workspace, kind, "target", target)
        if source == target:
            raise JethroError("relation.loop", "a relationship needs two ends")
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

    def propose_for(self, task_id: str, participant_id: str, *, because: str) -> dict:
        """Record a recommendation. This is not acceptance of responsibility."""
        return self.relate("proposed_for", task_id, participant_id, reason=because)

    def undertake(self, task_id: str, participant_id: str, *, because: str) -> dict:
        self._reason(because)
        workspace = self._load()
        self._task(workspace, task_id)
        self._require(workspace, "participants", participant_id)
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
    ) -> dict:
        """Record that this participant began work.

        Another participant's execution of the same task is a different record.
        A proposal or an inference is not authority to begin.
        """
        self._reason(because)
        if contribution is not None and contribution not in CONTRIBUTIONS:
            raise JethroError("contribution.mode", f"contribution must be one of {sorted(CONTRIBUTIONS)}")
        workspace = self._load()
        self._task(workspace, task_id)
        self._require_undertaken(workspace, task_id, participant_id)
        current = self._open_execution(workspace, task_id, participant_id)
        if current is not None:
            before = dict(current)
            current["status"] = "in_progress"
            current["because"] = because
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
                "because": because,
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

    def record_realisation(self, task_id: str, *, summary: str, because: str) -> dict:
        """Record that the task's outcome now holds. This call is explicit."""
        self._reason(because)
        workspace = self._load()
        self._task(workspace, task_id)
        result_id = new_id("result")
        result = {"id": result_id, "task_id": task_id, "summary": summary, "at": self.clock()}
        workspace["results"][result_id] = result
        evidence = {
            "id": new_id("rel"),
            "kind": "evidenced_by",
            "family": "realisation",
            "source": task_id,
            "target": result_id,
            "structural": False,
            "blocking": False,
            "status": "active",
            "reason": because,
            "detail": {"kind": "result", "establishes_outcome": True},
            "at": result["at"],
        }
        workspace["relationships"][evidence["id"]] = evidence
        realisation = self._set_outcome(workspace, task_id, "realised", because, evidence_id=result_id)
        self._close_reconsiderations(
            workspace, self._open_reconsiderations(workspace, task_id), "answered", because, result_id=result_id,
        )
        self._meet_conditions(workspace, kind="dependency_realised", ref=task_id, because=because)
        self._save(workspace)
        return dict(realisation)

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
        if delivery_id and delivery_id in workspace["deliveries"]:
            return list(workspace["deliveries"][delivery_id]["matched"])
        matched = self._meet_conditions(workspace, kind=kind, because=because, name=name, ref=ref)
        if delivery_id:
            workspace["deliveries"][delivery_id] = {
                "id": delivery_id,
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
        stored standing, which a reconsideration in another context leaves alone.
        """
        workspace = self._load()
        self._task(workspace, task_id)
        row = workspace["realisations"].get(task_id) or {}
        return {
            **row,
            "id": standing_id(task_id),
            "task_id": task_id,
            "status": outcome_standing(
                workspace, task_id, participant=participant, intent=intent, circumstances=circumstances,
            ),
            "recorded_status": row.get("status") or "open",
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
        self._reconsider_in(workspace, task_id, because, scope, context, evidence, reopened=True)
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
    ) -> list[dict]:
        """Changed evidence makes it pertinent to ask whether a realisation still suffices.

        Nothing is invalidated and no task is created. The task, and every
        realised task that relies on it through blocking relationships, gets a
        notice that names the reason, the context and how it was reached. The
        notices that are open for this origin and context are returned. ``via``
        is the last part of the path; the navigation card has the whole path.
        """
        self._reason(because)
        workspace = self._load()
        scope, context = self._reconsideration_context(
            workspace, task_id, scope, participant, intent, circumstances,
        )
        notices = self._reconsider_in(workspace, task_id, because, scope, context, evidence, reopened=False)
        self._save(workspace)
        return [dict(note) for note in notices]

    def confirm(
        self,
        task_id: str,
        *,
        because: str,
        scope: str | None = None,
        participant: str | None = None,
        intent: str | None = None,
        circumstances: list[str] | None = None,
    ) -> dict:
        """After reconsidering, the existing realisation still suffices.

        With no context, every open notice on the task is settled. Tasks that
        were being reconsidered only by way of this one no longer need to be,
        so their notices are withdrawn. A task still reached by another path
        keeps its notice.
        """
        self._reason(because)
        workspace = self._load()
        self._task(workspace, task_id)
        everything = scope is None and participant is None and intent is None and not circumstances
        scope, context = self._pertinence_context(
            workspace, "*" if everything else scope, participant, intent, circumstances,
        )
        notices = [
            note for note in self._open_reconsiderations(workspace, task_id)
            if everything or note["scope"] == scope
        ]
        row = workspace["realisations"].get(task_id)
        reopened = bool(row) and row["status"] == "under_reconsideration" and is_unconstrained(context)
        if not notices and not reopened:
            raise JethroError("reconsideration.missing", f"{task_id} is not being reconsidered in that context")
        self._close_reconsiderations(workspace, notices, "confirmed", because)
        if reopened:
            self._set_outcome(workspace, task_id, "realised", because, confirmed=True)
        else:
            self._event(
                workspace, task_id, "outcome_confirmed", because, None,
                {"id": standing_id(task_id), "task_id": task_id, "status": "realised", "scope": scope},
            )
        for episode in dict.fromkeys(note["episode"] for note in notices):
            self._withdraw_unreached(workspace, episode, because)
        self._save(workspace)
        return self._standing_in(workspace, task_id, context)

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

    def explain(self, task_id: str, **context) -> dict:
        """Why the task exists, for whom, what is happening, and what a change might affect."""
        return explanation(self._load(), task_id, **context)

    def _meet_conditions(self, workspace, *, kind, because, name=None, ref=None) -> list[dict]:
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
            condition["occurrences"] = int(condition.get("occurrences") or 0) + 1
            if condition.get("recurring"):
                condition["status"] = "waiting"
            else:
                condition["status"] = "met"
            status = effect_status[condition["effect"]]
            scope, context = self._pertinence_context(workspace, condition["scope"], None, None, None)
            self._event(
                workspace, condition["task_id"], "condition_met", because,
                {"condition": condition["id"]}, {"status": status, "scope": scope},
            )
            self._set_pertinence_in(
                workspace, condition["task_id"], scope=scope, context=context, status=status,
                because=because, basis="stated",
            )
            row = workspace["realisations"].get(condition["task_id"])
            if condition["effect"] == "reopen" and row and row["realised_count"] and row["status"] != "superseded":
                self._reconsider_in(
                    workspace, condition["task_id"], because, scope, context, None, reopened=True,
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
            "basis": basis,
            "origin": {"note": origin, "source": source},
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
        others = [
            row for row in others
            if row.get("purpose") != "intentional_repetition"
            and row.get("contribution") not in {"verification", "collaborative"}
        ]
        if not others:
            return
        record["redundancy"] = "unintentional"
        for other in others:
            other["redundancy"] = "unintentional"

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

    def _set_outcome(self, workspace, task_id, status, because, *, evidence_id=None, confirmed=False) -> dict:
        """Change the current standing. The event is the historical record of the change."""
        row = workspace["realisations"].get(task_id)
        before = None if row is None else {"id": row["id"], "status": row["status"]}
        if row is None:
            workspace["realisations"][task_id] = {
                "id": standing_id(task_id), "task_id": task_id, "status": "open", "because": "",
                "at": None, "evidence_id": None, "realised_count": 0,
            }
            row = workspace["realisations"][task_id]
        kind = "outcome_changed"
        if confirmed:
            kind = "outcome_confirmed"
        elif status == "realised":
            kind = "outcome_realised"
            row["realised_count"] += 1
        if evidence_id:
            row["evidence_id"] = evidence_id
        event = self._event(
            workspace, task_id, kind, because, before,
            {"id": row["id"], "task_id": task_id, "status": status, "evidence_id": row["evidence_id"]},
        )
        row.update({"status": status, "because": because, "at": event["at"]})
        return row

    def _standing_in(self, workspace, task_id: str, context: dict) -> dict:
        return {
            **workspace["realisations"][task_id],
            "status": outcome_standing(workspace, task_id, **context),
        }

    def _reconsideration_context(self, workspace, task_id, scope, participant, intent, circumstances):
        self._task(workspace, task_id)
        row = workspace["realisations"].get(task_id)
        if not row or not row["realised_count"]:
            raise JethroError("outcome.not_realised", "reopening requires a realisation to reconsider")
        if row["status"] == "superseded":
            raise JethroError("outcome.superseded", f"{task_id} has been superseded")
        if scope is None and participant is None and intent is None and not circumstances:
            scope = "*"
        return self._pertinence_context(workspace, scope, participant, intent, circumstances)

    def _reconsider_in(self, workspace, task_id, because, scope, context, evidence, *, reopened) -> list[dict]:
        """Carry the pertinence of reconsideration through the tasks that rely on this one.

        One origin and context share one episode while the origin's notice is
        open. Within it a task has at most one open notice. The same reason
        delivered again adds nothing. A new reason asks again about a task that
        was already settled.
        """
        notes = [
            note for note in workspace["reconsiderations"].values()
            if note["origin_task_id"] == task_id and note["scope"] == scope
        ]
        origin = next((note for note in notes if note["task_id"] == task_id and note["status"] == "pertinent"), None)
        episode = origin["episode"] if origin else new_id("episode")
        repeated = origin is not None and origin["because"] == because
        settled = {
            note["task_id"] for note in notes
            if note["episode"] == episode and (repeated or note["status"] == "pertinent")
        }
        row = workspace["realisations"][task_id]
        if reopened and is_unconstrained(context) and row["status"] == "realised":
            self._set_outcome(workspace, task_id, "under_reconsideration", because)
        noticed = {note["task_id"]: note for note in notes if note["episode"] == episode}
        network = {step["task_id"]: step for step in reliance_network(workspace, task_id)}
        for step in network.values():
            if step["task_id"] in settled:
                continue
            standing = workspace["realisations"].get(step["task_id"])
            if not standing or not standing["realised_count"] or standing["status"] == "superseded":
                # Nothing was concluded here that could need another look. It waits as before,
                # and a realised task beyond it still relies on the origin.
                if origin is None and step["depth"] == 1:
                    self._event(
                        workspace, step["task_id"], "dependency_reconsidered", because,
                        {"prerequisite": task_id}, {"scope": scope},
                    )
                continue
            path, relationship_ids, before = [step["task_id"]], [], step
            while before["before"] is not None:
                relationship_ids.insert(0, before["relationship_id"])
                before = network[before["before"]]
                path.insert(0, before["task_id"])
                if before["task_id"] in noticed:
                    break
            note = {
                "id": new_id("rcn"),
                "episode": episode,
                "after_notice_id": noticed[path[0]]["id"] if len(path) > 1 else None,
                "task_id": step["task_id"],
                "origin_task_id": task_id,
                "scope": scope,
                "context": context,
                "because": because,
                "evidence": list(evidence or []),
                "via": path,
                "via_relationship_ids": relationship_ids,
                "reached_from": step["reached_from"],
                "status": "pertinent",
                "at": self.clock(),
            }
            workspace["reconsiderations"][note["id"]] = note
            noticed[step["task_id"]] = note
            self._event(workspace, step["task_id"], "reconsideration_pertinent", because, None, note)
        return [
            note for note in workspace["reconsiderations"].values()
            if note["episode"] == episode and note["status"] == "pertinent"
        ]

    def _open_reconsiderations(self, workspace, task_id: str) -> list[dict]:
        return [
            note for note in workspace["reconsiderations"].values()
            if note["task_id"] == task_id and note["status"] == "pertinent"
        ]

    def _close_reconsiderations(self, workspace, notices, status, because, *, result_id=None) -> None:
        for note in notices:
            note["status"] = status
            note["closed_because"] = because
            note["closed_at"] = self.clock()
            if result_id:
                note["result_id"] = result_id
            self._event(
                workspace, note["task_id"], "reconsideration_closed", because,
                {"id": note["id"], "status": "pertinent"},
                {"id": note["id"], "status": status, "scope": note["scope"], "origin_task_id": note["origin_task_id"]},
            )

    def _withdraw_unreached(self, workspace, episode: str, because: str) -> None:
        """Withdraw notices that no longer have an unsettled path from the origin."""
        notes = [note for note in workspace["reconsiderations"].values() if note["episode"] == episode]
        open_notes = [note for note in notes if note["status"] == "pertinent"]
        still_open = {note["task_id"] for note in open_notes}
        confirmed = {note["task_id"] for note in notes if note["status"] == "confirmed"} - still_open
        origin = notes[0]["origin_task_id"]
        reached = {step["task_id"] for step in reliance_network(workspace, origin, stop=confirmed)}
        self._close_reconsiderations(
            workspace, [note for note in open_notes if note["task_id"] not in reached], "withdrawn", because,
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
            "arises_from": {"source": "tasks", "target": "circumstances"},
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
        if kind in {"depends_on", "enables", "part_of", "conditional_branch", "iterates_with", "succeeds"}:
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
        workspace["events"].append(event)
        return event

    @staticmethod
    def _reason(reason: str) -> None:
        if not isinstance(reason, str) or not reason.strip():
            raise JethroError("reason.missing", "a change needs a reason")


_FACET_VALUES = (
    "id", "task_id", "participant_id", "origin_task_id", "successor_id", "recurrence_id", "evidence_id",
    "episode", "status", "scope", "source", "target", "kind", "statement", "effect", "contribution",
    "purpose", "condition", "prerequisite", "binding", "definition",
)
_FACET_REFERENCES = (
    "relationship_ids", "retired_proposals", "bindings", "definitions", "path", "via", "via_relationship_ids",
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


def _default_clock() -> str:
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).isoformat()


def ensure_workspace(store: JsonStore) -> dict[str, Any]:
    current = store.load()
    if current.get("schema") != empty_workspace()["schema"]:
        raise JethroError("store.schema", "the store is not a Jethro workspace")
    return current
