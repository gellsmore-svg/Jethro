"""Task operations.

The methods record facts. They do not infer new tasks, call a model, or start
work because a recommendation exists.
"""

from __future__ import annotations

from typing import Any, Callable

from jethro.errors import JethroError
from jethro.model import BASES, PERTINENCE_STATUSES, RELATION_KINDS, check_id, empty_workspace, new_id
from jethro.navigation import card
from jethro.projection import blocking_dependencies, project
from jethro.store import JsonStore

Clock = Callable[[], str]


class Engine:
    def __init__(self, store: JsonStore | None = None, *, clock: Clock | None = None):
        self.store = store or JsonStore()
        self.clock = clock or _default_clock

    def add_participant(self, participant_id: str, name: str, kind: str) -> dict:
        check_id(participant_id)
        if kind not in {"human", "digital_mind", "other"}:
            raise JethroError("participant.kind", "kind must be human, digital_mind or other")
        workspace = self.store.load()
        if participant_id in workspace["participants"]:
            raise JethroError("participant.exists", participant_id)
        record = {"id": participant_id, "name": name, "kind": kind}
        workspace["participants"][participant_id] = record
        self._event(workspace, None, "participant_added", f"added participant {name}", None, record)
        self.store.save(workspace)
        return record

    def add_intent(self, intent_id: str, statement: str, *, holder: str | None = None) -> dict:
        return self._add_named(intent_id, "intents", {"statement": statement, "holder": holder})

    def add_outcome(self, outcome_id: str, statement: str, *, intent_id: str) -> dict:
        workspace = self.store.load()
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
        workspace = self.store.load()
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
        self.store.save(workspace)
        return task

    def revise_statement(self, task_id: str, statement: str, *, reason: str) -> dict:
        self._reason(reason)
        workspace = self.store.load()
        task = self._task(workspace, task_id)
        before = task["statement"]
        task["statement"] = statement
        task["updated_at"] = self.clock()
        self._event(workspace, task_id, "statement_revised", reason, {"statement": before}, {"statement": statement})
        self.store.save(workspace)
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
        workspace = self.store.load()
        self._endpoint(workspace, kind, "source", source)
        self._endpoint(workspace, kind, "target", target)
        if source == target:
            raise JethroError("relation.loop", "a relationship needs two ends")
        record = {
            "id": new_id("rel"),
            "kind": kind,
            "family": family,
            "source": source,
            "target": target,
            "structural": structural,
            "blocking": blocking,
            "status": "active",
            "reason": reason,
            "detail": dict(detail or {}),
            "at": self.clock(),
        }
        workspace["relationships"][record["id"]] = record
        task_id = source if source in workspace["tasks"] else None
        self._event(workspace, task_id, "relationship_added", reason, None, record)
        self.store.save(workspace)
        return record

    def retire_relationship(self, relationship_id: str, *, reason: str) -> dict:
        self._reason(reason)
        workspace = self.store.load()
        rel = workspace["relationships"].get(relationship_id)
        if rel is None:
            raise JethroError("relation.missing", relationship_id)
        before = rel["status"]
        rel["status"] = "retired"
        task_id = rel["source"] if rel["source"] in workspace["tasks"] else None
        self._event(
            workspace, task_id, "relationship_retired", reason,
            {"id": relationship_id, "status": before},
            {"id": relationship_id, "status": "retired"},
        )
        self.store.save(workspace)
        return rel

    def set_pertinence(
        self,
        task_id: str,
        *,
        scope: str,
        status: str,
        because: str,
        basis: str = "stated",
    ) -> dict:
        self._reason(because)
        if status not in PERTINENCE_STATUSES:
            raise JethroError("pertinence.status", f"status must be one of {sorted(PERTINENCE_STATUSES)}")
        if basis not in BASES:
            raise JethroError("task.basis", f"basis must be one of {sorted(BASES)}")
        workspace = self.store.load()
        self._task(workspace, task_id)
        self._scope(workspace, scope)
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
            "status": status,
            "because": because,
            "basis": basis,
            "active": True,
            "at": self.clock(),
        }
        workspace["pertinences"][record["id"]] = record
        self._event(
            workspace, task_id, "pertinence_changed", because,
            previous[-1] if previous else None, record,
        )
        self.store.save(workspace)
        return record

    def propose_for(self, task_id: str, participant_id: str, *, because: str) -> dict:
        """Record a recommendation. This is not acceptance of responsibility."""
        return self.relate("proposed_for", task_id, participant_id, reason=because)

    def undertake(self, task_id: str, participant_id: str, *, because: str) -> dict:
        self._reason(because)
        workspace = self.store.load()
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
        self.store.save(workspace)
        return record

    def release(self, task_id: str, participant_id: str, *, because: str) -> dict:
        self._reason(because)
        workspace = self.store.load()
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
        self.store.save(workspace)
        return found[-1]

    def begin(self, task_id: str, participant_id: str, *, because: str) -> dict:
        """Record that work began.

        A proposal or an inference is not authority to begin. The participant
        must already have undertaken the task. No other gate is applied.
        """
        self._reason(because)
        workspace = self.store.load()
        self._task(workspace, task_id)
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
        record = {
            "task_id": task_id,
            "status": "begun",
            "participant_id": participant_id,
            "because": because,
            "at": self.clock(),
        }
        before = workspace["executions"].get(task_id)
        workspace["executions"][task_id] = record
        self._event(workspace, task_id, "execution_begun", because, before, record)
        self.store.save(workspace)
        return record

    def record_process_run(self, task_id: str, run: dict, *, because: str, binding_id: str | None = None) -> dict:
        """Record a process walk. Completion here is not outcome realisation."""
        self._reason(because)
        workspace = self.store.load()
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
        self.store.save(workspace)
        return record

    def record_realisation(self, task_id: str, *, summary: str, because: str) -> dict:
        """Record that the task's outcome now holds. This call is explicit."""
        self._reason(because)
        workspace = self.store.load()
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
        before = workspace["realisations"].get(task_id)
        evidence_ids = list((before or {}).get("evidence_ids") or [])
        evidence_ids.append(result_id)
        realisation = {
            "task_id": task_id,
            "status": "realised",
            "because": because,
            "evidence_ids": evidence_ids,
            "at": result["at"],
        }
        workspace["realisations"][task_id] = realisation
        self._event(workspace, task_id, "outcome_realised", because, before, realisation)
        self._meet_conditions(workspace, kind="dependency_realised", ref=task_id, because=because)
        self.store.save(workspace)
        return realisation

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
    ) -> dict:
        self._reason(because)
        if effect not in {"become_pertinent", "reopen", "become_unnecessary"}:
            raise JethroError("condition.effect", "unsupported condition effect")
        workspace = self.store.load()
        self._task(workspace, task_id)
        self._scope(workspace, scope)
        record = {
            "id": new_id("cond"),
            "task_id": task_id,
            "effect": effect,
            "scope": scope,
            "when": {"kind": when_kind, "name": name, "ref": ref},
            "status": "waiting",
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
        self.store.save(workspace)
        return record

    def apply_event(self, *, kind: str, because: str, name: str | None = None, ref: str | None = None) -> list[dict]:
        self._reason(because)
        workspace = self.store.load()
        matched = self._meet_conditions(workspace, kind=kind, because=because, name=name, ref=ref)
        self.store.save(workspace)
        return matched

    def store_definition(self, definition: dict) -> dict:
        workspace = self.store.load()
        definition_id = definition["content_sha256"]
        check_id("p" + definition_id[:16])  # sha is hex; the stored key is the sha itself, checked below
        if not definition_id or any(ch not in "0123456789abcdef" for ch in definition_id):
            raise JethroError("process.identity", "definition id must be a sha256 hex digest")
        workspace["definitions"][definition_id] = definition
        self.store.save(workspace)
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
        self.store_definition(definition)
        known = {step["id"] for step in definition.get("steps") or []}
        known.update(step["name"] for step in definition.get("steps") or [] if step.get("name"))
        for step in steps or []:
            if step not in known:
                raise JethroError("process.step_missing", f"{step} is not a step of this definition")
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
        """Point the task at another process revision without changing its id."""
        workspace = self.store.load()
        self._task(workspace, task_id)
        previous = [
            rel for rel in workspace["relationships"].values()
            if rel["status"] == "active" and rel["kind"] == "realised_by" and rel["source"] == task_id
        ]
        for rel in previous:
            rel["status"] = "retired"
        if previous:
            self._event(
                workspace, task_id, "process_rebound", reason,
                {"bindings": [rel["id"] for rel in previous], "definitions": [rel["target"] for rel in previous]},
                None,
            )
            self.store.save(workspace)
        binding = self.bind_process(task_id, definition, reason=reason, **kwargs)
        return binding

    def derive_tasks(self, definition: dict, *, reason: str, basis: str = "inferred", intent_id: str | None = None) -> dict[str, str]:
        """Create one task per step and relate them from the accepted structure.

        Conditional, iterative and parallel edges are not copied as depends_on.
        Calling this is optional. A process does not have to become tasks.
        """
        from jethro.deborah_adapter import accepted_edges

        self._reason(reason)
        self.store_definition(definition)
        mapping: dict[str, str] = {}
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
        workspace = self.store.load()
        self._task(workspace, task_id)
        return blocking_dependencies(workspace, task_id)

    def traverse(self, task_id: str, *, kind: str | None = None, direction: str = "out") -> list[dict]:
        if direction not in {"out", "in", "both"}:
            raise JethroError("relation.direction", "direction must be out, in or both")
        workspace = self.store.load()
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

    def history(self, task_id: str) -> list[dict]:
        workspace = self.store.load()
        self._task(workspace, task_id)
        return [event for event in workspace["events"] if event.get("task_id") == task_id]

    def get_task(self, task_id: str) -> dict:
        return self._task(self.store.load(), task_id)

    def project(self, view: str, **kwargs) -> dict:
        return project(self.store.load(), view, **kwargs)

    def navigate(self, task_id: str, *, participant: str | None = None) -> dict:
        return card(self.store.load(), task_id, participant=participant)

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
            condition["status"] = "met"
            status = effect_status[condition["effect"]]
            previous = [
                row for row in workspace["pertinences"].values()
                if row["active"] and row["task_id"] == condition["task_id"] and row["scope"] == condition["scope"]
            ]
            for row in previous:
                row["active"] = False
            pertinence = {
                "id": new_id("pert"),
                "task_id": condition["task_id"],
                "scope": condition["scope"],
                "status": status,
                "because": because,
                "basis": "stated",
                "active": True,
                "at": self.clock(),
            }
            workspace["pertinences"][pertinence["id"]] = pertinence
            self._event(
                workspace, condition["task_id"], "condition_met", because,
                {"condition": condition["id"], "previous": previous[-1] if previous else None},
                pertinence,
            )
            matched.append(condition)
        return matched

    def _add_named(self, record_id: str, collection: str, fields: dict) -> dict:
        check_id(record_id)
        workspace = self.store.load()
        if record_id in workspace[collection]:
            raise JethroError("record.exists", record_id)
        record = {"id": record_id, **fields}
        workspace[collection][record_id] = record
        self.store.save(workspace)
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
        if kind in {"depends_on", "enables", "part_of", "conditional_branch", "iterates_with"}:
            self._require(workspace, "tasks", value)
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

    def _event(self, workspace, task_id, kind, reason, before, after) -> None:
        workspace["events"].append({
            "id": new_id("event"),
            "at": self.clock(),
            "task_id": task_id,
            "kind": kind,
            "reason": reason,
            "before": before,
            "after": after,
        })

    @staticmethod
    def _reason(reason: str) -> None:
        if not isinstance(reason, str) or not reason.strip():
            raise JethroError("reason.missing", "a change needs a reason")


def _default_clock() -> str:
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).isoformat()


def ensure_workspace(store: JsonStore) -> dict[str, Any]:
    current = store.load()
    if current.get("schema") != empty_workspace()["schema"]:
        raise JethroError("store.schema", "the store is not a Jethro workspace")
    return current
