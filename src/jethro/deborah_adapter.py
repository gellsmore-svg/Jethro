"""Bind Jethro tasks to Deborah processes without copying the process.

A document is parsed, then exported. When the export carries ``control``,
containment and reading order are taken from that export. An older export
that still flattens control into ``depends_on`` is read from the AST, and
those edges are not copied as task dependencies. A plan dictionary is read
the same way: ``control`` when it is present, otherwise the step construct.
"""

from __future__ import annotations

import hashlib
from typing import Any

from jethro.errors import JethroError

_DECISION = {"DECISION"}
_LOOP = {"ITERATE", "RECURSE"}
_PARALLEL = {"PARALLEL"}

_GAPS = [
    "document_to_plan copies every nested step into depends_on, including children of DECISION, ITERATE, RECURSE and PARALLEL. Those edges are not task dependencies.",
    "The exported construct of a step that carries a DECISION, ITERATE or PARALLEL line is STEP, so the plan dict alone loses the control construct.",
    "Sibling steps have no depends_on. Reading order is not a structural dependency. Synthetic ids sort lexicographically, so s10 is ready before s2.",
    "Step ids in the plan are synthetic. A name in angle brackets is the stable handle, and it is optional. BINDS tokens are stored and not resolved.",
    "A PROCESS export uses revision 1. A PLAN envelope carries the integer revision. Neither is a content digest. Jethro records a consumer sha256 and does not treat it as a Deborah field.",
    "interpret_plan walks every ready step. A completed or open walk is execution evidence, not realisation of the task outcome.",
    "StubHandler withholds a verdict only when the exported construct is DECISION or cognition is decide. A PROCESS step tagged HUMAN or GATED is exported as construct STEP, with the tag folded into the action. The stub then reports that step completed. Jethro does not read that completion as a human commitment or an outcome.",
]

_CONTROL_GAPS = [
    "Sibling reading_order is not an execution dependency. Ready steps are still released in synthetic id order, so s10 can run before s2. Jethro does not copy that order into depends_on.",
    "Plan step ids stay synthetic. source_step, name and step_ref are the stable handles. BINDS tokens are stored and not resolved.",
    "definition_ref identifies the exported plan revision. Jethro also records a consumer sha256 of the source text. Rebinding stays explicit.",
    "A stub walk sets establishes_outcome and performed_by_human to false. A skipped human step and a completed walk are execution evidence, not realisation of the task outcome.",
]


def load_document(text: str, *, source_label: str) -> dict[str, Any]:
    deborah = _deborah()
    document = deborah.parse_document(text)
    grammar_errors = list(deborah.validate_document(document))
    if grammar_errors or document.parse_errors:
        raise JethroError(
            "deborah.invalid",
            "Deborah rejected the document: " + "; ".join([*document.parse_errors, *grammar_errors]),
        )
    plan = _export_plan(deborah, document, text)
    plan_errors = deborah.validate_plan(plan, profile="full")
    if plan_errors:
        raise JethroError("deborah.invalid", "plan export is not conformant: " + "; ".join(plan_errors))
    process = _process(document)
    structure = _from_ast(process, plan) if process is not None else _from_plan(plan)
    return _definition(
        plan,
        structure,
        source_label=source_label,
        source_text=text,
        grammar_errors=[],
        plan_errors=[],
        deborah=deborah,
    )


def load_plan(plan: dict[str, Any], *, source_label: str, source_text: str | None = None) -> dict[str, Any]:
    """Read a validate_plan dictionary. Conditional constructs are not flattened."""
    deborah = _deborah()
    plan_errors = deborah.validate_plan(plan, profile="full")
    if plan_errors:
        raise JethroError("deborah.invalid", "plan is not conformant: " + "; ".join(plan_errors))
    text = source_text if source_text is not None else _canonical_plan(plan)
    return _definition(
        plan,
        _from_plan(plan),
        source_label=source_label,
        source_text=text,
        grammar_errors=[],
        plan_errors=[],
        deborah=deborah,
    )


def run_definition(definition: dict[str, Any]) -> dict[str, Any]:
    """Walk the exported plan with Deborah's stub handler.

    The handler does not call a model. The returned terminal is not an outcome.
    """
    _deborah()
    from deborah.runtime.interpreter import StubHandler, interpret_plan

    result = interpret_plan(definition["plan"], handler=StubHandler(), validate_profile="full")
    body = result.to_dict()
    body["establishes_outcome"] = False
    return body


def accepted_edges(definition: dict[str, Any]) -> list[dict[str, Any]]:
    return [edge for edge in definition["structure"]["edges"] if edge["accepted"]]


def _definition(plan, structure, *, source_label, source_text, grammar_errors, plan_errors, deborah) -> dict[str, Any]:
    digest = hashlib.sha256(source_text.encode("utf-8")).hexdigest()
    steps = []
    for step in plan.get("steps") or []:
        name = step.get("name")
        row = {
            "id": step.get("id"),
            "name": name,
            "name_stable": isinstance(name, str) and bool(name),
            "construct": step.get("construct"),
            "action": step.get("action"),
            "depends_on": list(step.get("depends_on") or []),
            "binds": list(step.get("binds") or []),
        }
        for key in ("source_step", "containment", "reading_order", "dependency_basis", "step_ref", "control"):
            if key in step:
                row[key] = step[key]
        steps.append(row)
    return {
        "source_label": source_label,
        "content_sha256": digest,
        "process_name": structure.get("process_name") or plan.get("plan_id"),
        "plan_id": plan.get("plan_id"),
        "plan_revision": plan.get("revision"),
        "plan": plan,
        "steps": steps,
        "structure": structure,
        "grammar_errors": grammar_errors,
        "plan_errors": plan_errors,
        "deborah_version": getattr(deborah, "__version__", None),
        "conformance_version": getattr(deborah, "CONFORMANCE_VERSION", None),
        "definition_ref": plan.get("definition_ref"),
        "gaps": _gaps(plan),
    }


def _from_ast(process, plan) -> dict[str, Any]:
    nodes = _preorder(process.steps)
    exported = [step for step in plan.get("steps") or [] if isinstance(step, dict)]
    gaps = []
    if len(nodes) != len(exported):
        gaps.append("the parsed steps and the exported plan steps differ in count; no edges were derived")
        return _structure(process.name, [], [], [], gaps)
    paired = list(zip(nodes, exported))
    by_node = {id(node): step for node, step in paired}
    edges = []
    suppressed = []
    groups = []
    for node, step in paired:
        controls = _controls(node)
        child_ids = []
        for child in node.children:
            child_step = by_node[id(child)]
            child_ids.append(child_step["id"])
            plan_edge = step["id"] in (child_step.get("depends_on") or [])
            common = {
                "source": child_step["id"],
                "target": step["id"],
                "source_name": child_step.get("name"),
                "target_name": step.get("name"),
            }
            edges.append({**common, "kind": "part_of", "accepted": True, "detail": {"composition": True}})
            if controls & _DECISION:
                condition = _modifier(node, "ON")
                edges.append({
                    **common, "kind": "conditional_branch", "accepted": True,
                    "detail": {"condition": condition, "exclusive": None},
                })
                if plan_edge:
                    suppressed.append({**common, "reason": "DECISION child; plan depends_on was not copied"})
            elif controls & _LOOP:
                edges.append({
                    **common, "kind": "iterates_with", "accepted": True,
                    "detail": {"until": _modifier(node, "UNTIL"), "max": _modifier(node, "MAX"), "base": _modifier(node, "BASE")},
                })
                if plan_edge:
                    suppressed.append({**common, "reason": "loop body; plan depends_on was not copied"})
            elif controls & _PARALLEL:
                if plan_edge:
                    suppressed.append({**common, "reason": "PARALLEL child; plan depends_on was not copied"})
            elif plan_edge:
                edges.append({**common, "kind": "depends_on", "accepted": True, "detail": {"source": "deborah.plan.depends_on"}})
        if controls & _DECISION:
            groups.append({"kind": "conditional", "parent": step["id"], "condition": _modifier(node, "ON"), "members": child_ids})
        elif controls & _LOOP:
            groups.append({
                "kind": "iterative", "parent": step["id"], "until": _modifier(node, "UNTIL"),
                "max": _modifier(node, "MAX"), "members": child_ids,
            })
        elif controls & _PARALLEL:
            groups.append({"kind": "independent", "parent": step["id"], "members": child_ids})
    reading = [{"id": step["id"], "name": step.get("name")} for _, step in paired]
    return _structure(getattr(process, "name", None), edges, suppressed, groups, gaps, reading)


def _from_plan(plan) -> dict[str, Any]:
    steps = [step for step in plan.get("steps") or [] if isinstance(step, dict)]
    if any(isinstance(step.get("control"), dict) for step in steps):
        return _from_controlled_plan(plan, steps)
    by_id = {step.get("id"): step for step in steps}
    edges = []
    suppressed = []
    members: dict[str, list[str]] = {}
    for step in steps:
        for dep in step.get("depends_on") or []:
            parent = by_id.get(dep)
            construct = str((parent or {}).get("construct") or "STEP").upper()
            common = {
                "source": step.get("id"),
                "target": dep,
                "source_name": step.get("name"),
                "target_name": None if parent is None else parent.get("name"),
            }
            if construct in _DECISION:
                edges.append({**common, "kind": "conditional_branch", "accepted": True, "detail": {"condition": None, "exclusive": None}})
                suppressed.append({**common, "reason": "depends_on a DECISION step"})
                members.setdefault(dep, []).append(step.get("id"))
            elif construct in _LOOP:
                edges.append({**common, "kind": "iterates_with", "accepted": True, "detail": {}})
                suppressed.append({**common, "reason": "depends_on an iterative step"})
            elif construct in _PARALLEL:
                suppressed.append({**common, "reason": "depends_on a PARALLEL step"})
                members.setdefault(dep, []).append(step.get("id"))
            else:
                edges.append({**common, "kind": "depends_on", "accepted": True, "detail": {"source": "deborah.plan.depends_on"}})
    groups = [
        {"kind": "independent" if str(by_id[parent].get("construct")).upper() in _PARALLEL else "conditional",
         "parent": parent, "members": kids}
        for parent, kids in members.items()
    ]
    reading = [{"id": step.get("id"), "name": step.get("name")} for step in steps]
    return _structure(plan.get("plan_id"), edges, suppressed, groups, [], reading)


def _from_controlled_plan(plan, steps) -> dict[str, Any]:
    """Read containment and control. An absent depends_on edge stays absent."""
    by_id = {step.get("id"): step for step in steps}
    edges = []
    members: dict[str, list[str]] = {}
    kinds: dict[str, str] = {}
    for step in steps:
        parent_id = step.get("containment")
        parent = by_id.get(parent_id)
        kind = str(((parent or {}).get("control") or {}).get("kind") or "")
        own_kind = str((step.get("control") or {}).get("kind") or "")
        if own_kind != "unresolved":
            for dep in step.get("depends_on") or []:
                if dep == parent_id:
                    continue
                other = by_id.get(dep)
                edges.append({
                    "source": step.get("id"),
                    "target": dep,
                    "source_name": step.get("name"),
                    "target_name": None if other is None else other.get("name"),
                    "kind": "depends_on",
                    "accepted": True,
                    "detail": {"source": "deborah.plan.depends_on"},
                })
        if not parent_id:
            continue
        common = {
            "source": step.get("id"),
            "target": parent_id,
            "source_name": step.get("name"),
            "target_name": None if parent is None else parent.get("name"),
        }
        edges.append({**common, "kind": "part_of", "accepted": True, "detail": {"composition": True}})
        if kind == "conditional":
            edges.append({
                **common, "kind": "conditional_branch", "accepted": True,
                "detail": {"condition": _control_modifier(parent, "ON"), "exclusive": None},
            })
            members.setdefault(parent_id, []).append(step.get("id"))
            kinds[parent_id] = "conditional"
        elif kind == "iterative":
            edges.append({
                **common, "kind": "iterates_with", "accepted": True,
                "detail": {
                    "until": _control_modifier(parent, "UNTIL"),
                    "max": _control_modifier(parent, "MAX"),
                    "base": _control_modifier(parent, "BASE"),
                },
            })
            members.setdefault(parent_id, []).append(step.get("id"))
            kinds[parent_id] = "iterative"
        elif kind == "parallel":
            members.setdefault(parent_id, []).append(step.get("id"))
            kinds[parent_id] = "independent"
        elif kind == "unresolved":
            continue
        elif step.get("dependency_basis") == "containment" or parent_id in (step.get("depends_on") or []):
            edges.append({**common, "kind": "depends_on", "accepted": True, "detail": {"source": "deborah.plan.containment"}})
    groups = [
        {"kind": kinds.get(parent, "independent"), "parent": parent, "members": kids}
        for parent, kids in members.items()
    ]
    reading = [
        {"id": step.get("id"), "name": step.get("name")}
        for step in sorted(steps, key=lambda item: (item.get("reading_order") is None, item.get("reading_order") or 0, str(item.get("id"))))
    ]
    return _structure(plan.get("plan_id"), edges, [], groups, [], reading)


def _structure(process_name, edges, suppressed, groups, gaps, reading=None) -> dict[str, Any]:
    return {
        "process_name": process_name,
        "edges": edges,
        "suppressed_plan_dependencies": suppressed,
        "groups": groups,
        "reading_order": reading or [],
        "document_gaps": gaps,
    }


def _process(document):
    if document.plans and document.plans[0].process is not None:
        return document.plans[0].process
    if document.processes:
        return document.processes[0]
    return None


def _preorder(steps) -> list[Any]:
    ordered = []

    def visit(nodes):
        for node in nodes:
            ordered.append(node)
            visit(node.children)

    visit(steps)
    return ordered


def _controls(node) -> set[str]:
    found = set()
    if node.construct:
        found.add(str(node.construct).upper())
    for line in node.construct_lines:
        found.add(str(line.construct).upper())
    return found


def _modifier(node, key: str) -> str | None:
    for line in node.construct_lines:
        value = (line.parsed_modifiers or {}).get(key)
        if value:
            return value
    parsed = getattr(node, "parsed_modifiers", None) or {}
    return parsed.get(key)


def _canonical_plan(plan: dict) -> str:
    import json
    return json.dumps(plan, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _export_plan(deborah, document, text: str):
    export = deborah.document_to_plan
    try:
        import inspect
        parameters = inspect.signature(export).parameters
    except (TypeError, ValueError):
        parameters = {}
    try:
        if "source_text" in parameters:
            return export(document, source_text=text)
        return export(document)
    except ValueError as exc:
        raise JethroError("deborah.invalid", str(exc)) from exc


def _gaps(plan) -> list[str]:
    steps = [step for step in plan.get("steps") or [] if isinstance(step, dict)]
    if any(isinstance(step.get("control"), dict) for step in steps):
        return list(_CONTROL_GAPS)
    return list(_GAPS)


def _control_modifier(step, key: str) -> str | None:
    if not isinstance(step, dict):
        return None
    control = step.get("control") or {}
    parsed = control.get("modifiers") or {}
    if isinstance(parsed, dict) and parsed.get(key):
        return parsed[key]
    for line in control.get("lines") or []:
        for modifier in line.get("modifiers") or []:
            if isinstance(modifier, str) and modifier.upper().startswith(key + ":"):
                return modifier.split(":", 1)[1].strip()
    return None


def _deborah():
    try:
        import deborah
    except ImportError as exc:
        raise JethroError(
            "deborah.missing",
            "Deborah is not importable. Jethro does not vendor it and does not imitate its plan format.",
        ) from exc
    return deborah
