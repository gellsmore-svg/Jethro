"""Capability manifest for discovery.

Built with Keturah when that package is importable, using its current
manifest contract. The dict is the same shape either way. Listing a
capability does not authorise a call, and nothing here runs unattended.
"""

from __future__ import annotations

from jethro import __version__

_DESCRIPTION = (
    "Relational task projection. The caller supplies facts. "
    "Pertinence is relative to an intent, a participant and the applicable circumstances. "
    "A recommendation is not a commitment. A contribution does not create a second task. "
    "A process run is not an outcome. Reopening a task keeps the earlier realisation."
)


def build_manifest() -> dict:
    try:
        from keturah import capability, manifest
    except ImportError:
        return _plain()
    built = manifest(
        "jethro",
        version=__version__,
        description=_DESCRIPTION,
        capabilities=[capability(name, description, input_schema=inputs, output_schema=_OBJECT, tags=tags)
                      for name, description, inputs, tags in _CAPABILITIES],
    )
    return built.to_dict()


def _plain() -> dict:
    return {
        "schema_version": "1.0",
        "product": "jethro",
        "version": __version__,
        "description": _DESCRIPTION,
        "capabilities": [
            {
                "name": name,
                "description": description,
                "kind": "tool",
                "input_schema": inputs,
                "output_schema": _OBJECT,
                "tags": tags,
            }
            for name, description, inputs, tags in _CAPABILITIES
        ],
    }


_OBJECT = {"type": "object"}
_STRINGS = {"type": "array", "items": {"type": "string"}}

_CAPABILITIES = (
    (
        "inspect_task",
        "Return the public navigation card for one existing task.",
        {"type": "object", "properties": {"task_id": {"type": "string"}}, "required": ["task_id"]},
        ["task", "navigation"],
    ),
    (
        "project_tasks",
        "Return one purposeful view for a participant, an intent, or both. Each item names why it appears, including attention, standing and relative pertinence.",
        {"type": "object", "properties": {"view": {"type": "string"}, "participant": {"type": "string"}},
         "required": ["view"]},
        ["task", "projection"],
    ),
    (
        "relate_tasks",
        "Record a relationship supplied by the caller. This does not execute either task.",
        {"type": "object", "properties": {
            "kind": {"type": "string"}, "source": {"type": "string"}, "target": {"type": "string"},
            "reason": {"type": "string"},
        }, "required": ["kind", "source", "target", "reason"]},
        ["task", "relationship"],
    ),
    (
        "record_commitment",
        "Record that a participant has undertaken a task. A proposal alone is refused as authority to begin.",
        {"type": "object", "properties": {
            "task_id": {"type": "string"}, "participant_id": {"type": "string"}, "because": {"type": "string"},
        }, "required": ["task_id", "participant_id", "because"]},
        ["task", "commitment"],
    ),
    (
        "record_realisation",
        "Record a result and judge that it suffices, for the intent or participant named and no other. A completed process run does not do this.",
        {"type": "object", "properties": {
            "task_id": {"type": "string"}, "summary": {"type": "string"}, "because": {"type": "string"},
            "participant": {"type": "string"}, "intent": {"type": "string"}, "evidence": _STRINGS,
        }, "required": ["task_id", "summary", "because"]},
        ["task", "realisation"],
    ),
    (
        "explain_task",
        "Answer why a task exists, for whom, what is happening, what prevents progress and what a change might affect.",
        {"type": "object", "properties": {
            "task_id": {"type": "string"}, "participant": {"type": "string"}, "intent": {"type": "string"},
        }, "required": ["task_id"]},
        ["task", "navigation"],
    ),
    (
        "reconsider_task",
        "Record that changed evidence makes it pertinent to ask whether a realisation, and what relies on it, still suffices. This invalidates nothing.",
        {"type": "object", "properties": {
            "task_id": {"type": "string"}, "because": {"type": "string"}, "intent": {"type": "string"},
            "evidence": _STRINGS, "delivery_id": {"type": "string"},
        }, "required": ["task_id", "because"]},
        ["task", "reconsideration"],
    ),
    (
        "report_change",
        "Report that something tasks rest on, such as an understanding, a decision or a requirement, has changed where it is held. The tasks it touches are returned. This invalidates nothing.",
        {"type": "object", "properties": {
            "reference": {"type": "string"}, "because": {"type": "string"}, "intent": {"type": "string"},
            "evidence": _STRINGS, "delivery_id": {"type": "string"}, "aspects": _STRINGS, "follows": _STRINGS,
        }, "required": ["reference", "because"]},
        ["task", "reconsideration"],
    ),
    (
        "identify_task",
        "Say whether some work is an existing task, matters in another context, or is a task of its own. Without that judgement, tasks that share recorded facts are returned and nothing is recorded.",
        {"type": "object", "properties": {
            "statement": {"type": "string"}, "because": {"type": "string"}, "identity": {"type": "string"},
            "task_id": {"type": "string"}, "participant": {"type": "string"}, "intent": {"type": "string"},
            "delivery_id": {"type": "string"},
        }, "required": ["statement", "because"]},
        ["task", "identity"],
    ),
    (
        "take_up_changes",
        "Apply a run of another component's changes once, and remember in the same save how far it was read.",
        {"type": "object", "properties": {
            "source": {"type": "string"}, "changes": {"type": "array", "items": _OBJECT}, "after": {}, "through": {},
        }, "required": ["source", "changes", "after", "through"]},
        ["task", "recovery"],
    ),
)
