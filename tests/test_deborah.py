"""Deborah interoperability against the installed checkout, not a lookalike plan."""

from __future__ import annotations

from pathlib import Path

import pytest

pytestmark = pytest.mark.integration

from jethro.deborah_adapter import accepted_edges, load_document, load_plan, run_definition
from jethro.errors import JethroError

EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "shape-specification.cairn.md"


def _plan(steps, *, plan_id="plan-exercise", revision=1):
    return {
        "plan_id": plan_id,
        "revision": revision,
        "objective": "Exercise one structural case.",
        "status": "draft",
        "steps": steps,
        "stopping_conditions": ["Stop when the case is recorded."],
        "revision_decision": "stable",
    }


def _step(step_id, action, construct="STEP", depends_on=None, name=None):
    body = {
        "id": step_id,
        "action": action,
        "construct": construct,
        "status": "pending",
        "depends_on": list(depends_on or []),
    }
    if name:
        body["name"] = name
    return body


def _kinds(definition, kind):
    return [edge for edge in accepted_edges(definition) if edge["kind"] == kind]


def test_process_document_keeps_control_structure():
    definition = load_document(EXAMPLE.read_text(encoding="utf-8"), source_label="examples/shape-specification.cairn.md")
    names = [step["name"] for step in definition["steps"]]
    assert names == [
        "gather", "decide-shape", "narrow", "broaden", "draft", "revise-draft",
        "review-pair", "human-pass", "mind-pass", "record", "file-record",
    ]
    decide = next(step for step in definition["steps"] if step["name"] == "decide-shape")
    assert decide["construct"] == "STEP"
    assert "GATED" in decide["action"]
    dependencies = [(edge["source_name"], edge["target_name"]) for edge in _kinds(definition, "depends_on")]
    assert dependencies == [("file-record", "record")]
    assert {edge["source_name"] for edge in _kinds(definition, "conditional_branch")} == {"narrow", "broaden"}
    assert {edge["detail"]["condition"] for edge in _kinds(definition, "conditional_branch")} == {"slice-breadth"}
    loops = _kinds(definition, "iterates_with")
    assert [edge["source_name"] for edge in loops] == ["revise-draft"]
    assert loops[0]["detail"]["until"] == "draft-accepted"
    assert loops[0]["detail"]["max"] == "4"
    assert {edge["source_name"] for edge in _kinds(definition, "part_of")} == {
        "narrow", "broaden", "revise-draft", "human-pass", "mind-pass", "file-record",
    }
    assert {group["kind"] for group in definition["structure"]["groups"]} == {"conditional", "iterative", "independent"}
    sibling = [edge for edge in accepted_edges(definition) if edge["kind"] == "depends_on" and edge["source_name"] == "draft"]
    assert sibling == []
    assert definition["plan_revision"] == 1
    assert definition["process_name"] == "ShapeSpecification"
    assert definition["content_sha256"]
    exported = {step["name"]: step for step in definition["plan"]["steps"]}
    if isinstance(exported["decide-shape"].get("control"), dict):
        assert exported["decide-shape"]["control"]["kind"] == "conditional"
        assert exported["narrow"]["depends_on"] == []
        assert exported["file-record"]["dependency_basis"] == "containment"
        assert exported["file-record"]["containment"]
        assert definition["structure"]["suppressed_plan_dependencies"] == []
        assert definition["definition_ref"] == definition["plan"]["definition_ref"]
        assert definition["plan"]["content_sha256"] == definition["content_sha256"]
        assert not any("copies every nested step" in gap for gap in definition["gaps"])
        assert any("synthetic id" in gap for gap in definition["gaps"])
    else:
        reasons = " ".join(edge["reason"] for edge in definition["structure"]["suppressed_plan_dependencies"])
        assert "DECISION" in reasons
        assert "loop" in reasons
        assert "PARALLEL" in reasons
        assert any("depends_on" in gap for gap in definition["gaps"])
        assert any("StubHandler" in gap for gap in definition["gaps"])


def test_plan_dict_respects_constructs_and_does_not_invent_sequence():
    sequential = load_plan(
        _plan([
            _step("write", "Write.", name="write"),
            _step("check", "Check.", name="check", depends_on=["write"]),
        ]),
        source_label="sequential",
        source_text="sequential-text",
    )
    assert [(edge["source"], edge["target"]) for edge in _kinds(sequential, "depends_on")] == [("check", "write")]

    independent = load_plan(
        _plan([
            _step("left", "Left.", name="left"),
            _step("right", "Right.", name="right"),
        ]),
        source_label="independent",
        source_text="independent-text",
    )
    assert _kinds(independent, "depends_on") == []

    conditional = load_plan(
        _plan([
            _step("choose", "Choose.", construct="DECISION", name="choose"),
            _step("narrow", "Narrow.", name="narrow", depends_on=["choose"]),
            _step("broaden", "Broaden.", name="broaden", depends_on=["choose"]),
        ]),
        source_label="conditional",
        source_text="conditional-text",
    )
    assert _kinds(conditional, "depends_on") == []
    assert {edge["source"] for edge in _kinds(conditional, "conditional_branch")} == {"narrow", "broaden"}
    assert conditional["structure"]["suppressed_plan_dependencies"]

    iterated = load_plan(
        _plan([
            _step("draft", "Draft.", construct="ITERATE", name="draft"),
            _step("revise", "Revise.", name="revise", depends_on=["draft"]),
        ]),
        source_label="iterated",
        source_text="iterated-text",
    )
    assert _kinds(iterated, "depends_on") == []
    assert [edge["source"] for edge in _kinds(iterated, "iterates_with")] == ["revise"]

    parallel = load_plan(
        _plan([
            _step("review", "Review.", construct="PARALLEL", name="review"),
            _step("human", "Human.", name="human", depends_on=["review"]),
            _step("mind", "Mind.", name="mind", depends_on=["review"]),
        ]),
        source_label="parallel",
        source_text="parallel-text",
    )
    assert _kinds(parallel, "depends_on") == []
    assert parallel["structure"]["groups"][0]["kind"] == "independent"
    assert set(parallel["structure"]["groups"][0]["members"]) == {"human", "mind"}

    controlled = load_plan(
        _plan([
            {
                "id": "choose",
                "name": "choose",
                "action": "Choose.",
                "construct": "STEP",
                "status": "pending",
                "depends_on": [],
                "reading_order": 0,
                "control": {
                    "kind": "conditional",
                    "construct": "STEP",
                    "resolved": True,
                    "lines": [{"construct": "DECISION", "text": "", "modifiers": ["ON: slice-breadth"]}],
                    "modifiers": {"ON": "slice-breadth"},
                },
            },
            {
                "id": "narrow",
                "name": "narrow",
                "action": "Narrow.",
                "construct": "STEP",
                "status": "pending",
                "depends_on": [],
                "containment": "choose",
                "reading_order": 0,
                "control": {"kind": "step", "construct": "STEP", "resolved": True, "lines": [], "modifiers": {}},
            },
            {
                "id": "hold",
                "name": "hold",
                "action": "Hold.",
                "construct": "AWAIT",
                "status": "pending",
                "depends_on": ["choose"],
                "reading_order": 1,
                "control": {"kind": "unresolved", "construct": "AWAIT", "resolved": False, "lines": [], "modifiers": {}},
            },
        ]),
        source_label="controlled",
        source_text="controlled-text",
    )
    assert _kinds(controlled, "depends_on") == []
    assert controlled["structure"]["suppressed_plan_dependencies"] == []
    branches = _kinds(controlled, "conditional_branch")
    assert [edge["source"] for edge in branches] == ["narrow"]
    assert branches[0]["detail"]["condition"] == "slice-breadth"
    assert not any(edge["source"] == "hold" and edge["kind"] == "depends_on" for edge in accepted_edges(controlled))


def test_run_is_evidence_and_a_gated_export_is_not_a_decision():
    definition = load_document(EXAMPLE.read_text(encoding="utf-8"), source_label="examples/shape-specification.cairn.md")
    result = run_definition(definition)
    assert result["establishes_outcome"] is False
    assert result["errors"] == []
    by_id = {step["id"]: step for step in definition["steps"]}
    ran = [step["id"] for step in result["steps"]]
    assert set(ran) == set(by_id)
    if result["steps"] and "establishes_outcome" in result["steps"][0]:
        assert all(step["establishes_outcome"] is False for step in result["steps"])
        assert all(step["performed_by_human"] is False for step in result["steps"])
        assert all(step["status"] in {"completed", "skipped"} for step in result["steps"])
        assert result["terminal"] == "complete"
    else:
        assert result["terminal"] == "complete"
        assert all(step["status"] == "completed" for step in result["steps"])
    decide_id = next(step["id"] for step in definition["steps"] if step["name"] == "decide-shape")
    record_id = next(step["id"] for step in definition["steps"] if step["name"] == "record")
    assert ran.index(record_id) < ran.index(decide_id)


def test_bindings_instances_revision_and_tasks_without_a_process(engine):
    text = EXAMPLE.read_text(encoding="utf-8")
    first = load_document(text, source_label="examples/shape-specification.cairn.md")
    second = load_document(text + "\n", source_label="examples/shape-specification.cairn.md")
    assert first["content_sha256"] != second["content_sha256"]
    assert second["plan_revision"] == 1

    engine.add_participant("participant-ada", "Ada", "human")
    engine.add_intent("intent-ship", "Ship the product.", holder="participant-ada")
    engine.add_task("Draft the specification.", task_id="task-draft", basis="inferred", origin="Identified.")
    engine.add_task("Draft another instance.", task_id="task-again", basis="inferred", origin="Identified.")
    engine.add_task("No process.", task_id="task-plain", basis="stated", origin="Stated.")
    engine.add_task("Across processes.", task_id="task-other", basis="stated", origin="Stated.")

    several = engine.bind_process(
        "task-draft", first, mode="steps",
        steps=["gather", "draft"],
        reason="One task is realised by two named steps.",
    )
    assert several["detail"]["steps"] == ["gather", "draft"]
    engine.bind_process(
        "task-draft", first, mode="instance", instance_id="instance-a",
        reason="This task uses one instance of the process.",
    )
    engine.bind_process(
        "task-again", first, mode="instance", instance_id="instance-b",
        reason="Another task uses the same process definition.",
    )
    rebound = engine.rebind_process(
        "task-again", second, mode="process",
        reason="The consumer digest changed, so the task was explicitly rebound.",
    )
    assert rebound["target"] == second["content_sha256"]
    active = [
        rel["target"] for rel in engine.traverse("task-again", kind="realised_by")
    ]
    assert active == [second["content_sha256"]]
    assert any(event["kind"] == "process_rebound" for event in engine.history("task-again"))
    assert engine.get_task("task-again")["id"] == "task-again"
    assert engine.navigate("task-plain")["realising_process"] is None

    other = load_plan(
        _plan([_step("only", "Only step.", name="only")], plan_id="plan-other"),
        source_label="other",
        source_text="other-process",
    )
    engine.bind_process("task-other", other, mode="process", reason="A different process.")
    engine.relate(
        "depends_on", "task-other", "task-draft",
        reason="The dependency is between tasks, not inside either process.",
    )
    assert engine.dependencies("task-other")[0]["task_id"] == "task-draft"
    assert engine.dependencies("task-other")[0]["met"] is False


def test_optional_derivation_copies_only_accepted_edges(engine):
    definition = load_document(EXAMPLE.read_text(encoding="utf-8"), source_label="examples/shape-specification.cairn.md")
    engine.add_intent("intent-ship", "Ship the product.", holder=None)
    mapping = engine.derive_tasks(definition, reason="Optional decomposition into step tasks.", intent_id="intent-ship")
    file_task = mapping["file-record"]
    record_task = mapping["record"]
    narrow_task = mapping["narrow"]
    decide_task = mapping["decide-shape"]
    deps = engine.dependencies(file_task)
    assert [item["task_id"] for item in deps] == [record_task]
    assert engine.dependencies(narrow_task) == []
    kinds = {rel["kind"] for rel in engine.traverse(narrow_task)}
    assert "depends_on" not in kinds
    assert "conditional_branch" in kinds
    assert "part_of" in kinds
    assert engine.get_task(decide_task)["id"] == decide_task
    assert len(engine.store.load()["tasks"]) == len(definition["steps"])


def test_invalid_document_and_plan_are_rejected():
    with pytest.raises(JethroError) as raised:
        load_document("PROCESS Broken\n  this is not a numbered step\n", source_label="broken")
    assert raised.value.code == "deborah.invalid"
    cyclic = _plan([
        _step("a", "A.", depends_on=["b"]),
        _step("b", "B.", depends_on=["a"]),
    ])
    with pytest.raises(JethroError) as raised:
        load_plan(cyclic, source_label="cyclic", source_text="cyclic")
    assert raised.value.code == "deborah.invalid"


def test_step_mode_rejects_an_unknown_step(engine):
    definition = load_document(EXAMPLE.read_text(encoding="utf-8"), source_label="examples/shape-specification.cairn.md")
    engine.add_task("Draft.", task_id="task-draft", basis="stated", origin="Stated.")
    with pytest.raises(JethroError) as raised:
        engine.bind_process("task-draft", definition, mode="step", steps=["missing"], reason="No such step.")
    assert raised.value.code == "process.step_missing"
    with pytest.raises(JethroError) as raised:
        engine.bind_process("task-draft", definition, mode="instance", reason="No instance id.")
    assert raised.value.code == "process.instance"


def test_process_bindings_and_runs_survive_in_the_record_log(tmp_path):
    from jethro.engine import Engine
    from jethro.tirzah_store import TirzahStore

    engine = Engine(TirzahStore(tmp_path / "log"))
    text = EXAMPLE.read_text(encoding="utf-8")
    definition = load_document(text, source_label="example")
    mapping = engine.derive_tasks(definition, reason="Each step is work here.")
    assert engine.store.load()["revision"] == 1  # one change, however many steps
    task_id = mapping["draft"]
    first = engine.navigate(task_id)["realising_process"]
    run = engine.record_process_run(
        task_id, run_definition(definition), because="Walked.", binding_id=first["binding_id"],
    )
    revised = load_document(text + "\n", source_label="example")
    engine.rebind_process(task_id, revised, mode="step", steps=["draft"], reason="The text was revised.")

    fresh = Engine(TirzahStore(tmp_path / "log"))
    card = fresh.navigate(task_id)
    assert card["realising_process"]["definition_id"] == revised["content_sha256"]
    assert card["standing"]["outcome"] == "open"
    # The run still names the binding it was made under, and that binding is still recorded.
    under = fresh.store.related("runs", run["id"], "run_under")["items"][0]["id"]
    assert under == first["binding_id"]
    retired = fresh.store.record("relationships", under)
    assert (retired["status"], retired["target"]) == ("retired", definition["content_sha256"])
    assert [row["definition_id"] for row in card["realising_processes"]] == [revised["content_sha256"]]
    assert "process_rebound" in [event["kind"] for event in fresh.history(task_id)]
