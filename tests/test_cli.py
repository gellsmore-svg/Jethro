"""The command line is a thin caller of the public operations."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from jethro.cli import main

ROOT = Path(__file__).resolve().parents[1]


def test_init_add_and_project(tmp_path, capsys):
    store = tmp_path / "jethro.json"
    assert main(["--store", str(store), "init"]) == 0
    assert store.name in capsys.readouterr().out
    assert main(["--store", str(store), "task", "add", "Write the note.", "--id", "task-note"]) == 0
    added = json.loads(capsys.readouterr().out)
    assert added["id"] == "task-note"
    assert main(["--store", str(store), "navigate", "task-note"]) == 0
    card = json.loads(capsys.readouterr().out)
    assert card["schema"] == "jethro.navigation.v1"
    assert card["task"]["id"] == "task-note"
    assert main(["--store", str(store), "project", "proposed"]) == 1
    assert "participant" in capsys.readouterr().err


def test_contract(capsys):
    assert main(["contract"]) == 0
    contract = json.loads(capsys.readouterr().out)
    assert contract["schema"] == "jethro.public.v1"
    assert "actionable" in contract["views"]


def test_demo(capsys):
    pytest.importorskip("deborah")
    assert main(["demo"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["ids_unchanged"] is True
    assert "task-review-spec" in report["task_ids"]
    assert report["after_process_run"]["establishes_outcome"] is False


def test_deborah_inspection():
    pytest.importorskip("deborah")
    from io import StringIO
    import contextlib

    buffer = StringIO()
    with contextlib.redirect_stdout(buffer):
        code = main(["deborah", str(ROOT / "examples" / "shape-specification.cairn.md")])
    assert code == 0
    payload = json.loads(buffer.getvalue())
    assert payload["process_name"] == "ShapeSpecification"
    assert payload["accepted_edges"]
    assert payload["gaps"]


def test_missing_task_is_an_error(tmp_path, capsys):
    store = tmp_path / "jethro.json"
    assert main(["--store", str(store), "task", "show", "task-missing"]) == 1
    assert "task-missing" in capsys.readouterr().err
