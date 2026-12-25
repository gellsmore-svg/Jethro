"""Keturah discovery. Discovery is not a call."""

from __future__ import annotations

import pytest

from jethro.manifest import _plain, build_manifest


def test_manifest_names_the_public_operations():
    manifest = build_manifest()
    assert manifest["schema_version"] == "1.0"
    assert manifest["product"] == "jethro"
    assert manifest["version"] == "0.5.0"
    names = [item["name"] for item in manifest["capabilities"]]
    assert names == [
        "inspect_task", "project_tasks", "relate_tasks", "record_commitment", "record_realisation",
        "explain_task", "reconsider_task", "report_change", "identify_task",
        "take_up_changes",
    ]
    for item in manifest["capabilities"]:
        assert "." not in item["name"]
        assert item["kind"] == "tool"
        assert "budget_class" not in item.get("cost", {})
        assert "confidence" not in item.get("evidence", {})
    plain = _plain()
    assert plain["schema_version"] == "1.0"
    assert [item["name"] for item in plain["capabilities"]] == names


@pytest.mark.integration
def test_keturah_accepts_the_manifest():
    from keturah import validate_manifest

    errors = validate_manifest(build_manifest())
    assert errors == []
