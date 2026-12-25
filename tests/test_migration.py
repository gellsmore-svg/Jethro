"""Moving a workspace between versions and stores."""

from __future__ import annotations

import json

import pytest

pytestmark = pytest.mark.integration

from test_store_integrity import _v2_workspace
from test_tirzah import _lifecycle

from jethro.cli import main
from jethro.engine import Engine
from jethro.errors import JethroError
from jethro.migration import import_workspace
from jethro.store import COLLECTIONS, JsonStore
from jethro.tirzah_store import TirzahStore


def _same(left, right) -> bool:
    return all(left[name] == right[name] for name in COLLECTIONS)


def test_a_workspace_survives_json_to_tirzah_and_back(tmp_path):
    source = JsonStore(tmp_path / "w.json")
    _lifecycle(Engine(source))
    report = import_workspace(tmp_path / "w.json", TirzahStore(tmp_path / "log"))
    assert report["kind"] == "json" and report["recovered"] == []
    import_workspace(tmp_path / "log", JsonStore(tmp_path / "back.json"))
    back = JsonStore(tmp_path / "back.json").load()
    assert _same(back, source.load())
    assert back["events"][:-2] == source.load()["events"]
    assert [event["kind"] for event in back["events"][-2:]] == ["workspace_imported"] * 2
    with pytest.raises(JethroError) as raised:
        import_workspace(tmp_path / "w.json", TirzahStore(tmp_path / "log"))
    assert raised.value.code == "migration.destination"


def test_a_v2_json_file_is_imported_with_its_history(tmp_path, capsys):
    path = tmp_path / "old.json"
    path.write_text(json.dumps(_v2_workspace()))
    original = path.read_bytes()
    assert main(["migrate", str(path), str(tmp_path / "log"), "--tirzah"]) == 0
    assert json.loads(capsys.readouterr().out)["counts"]["archives"] == 2
    assert path.read_bytes() == original
    engine = Engine(TirzahStore(tmp_path / "log"))
    assert len(engine.realisation("task-a")["history"]) == 3
    assert main(["--store", str(tmp_path / "log"), "navigate", "task-a"]) == 0


def test_a_0_2_snapshot_recovers_the_task_its_realisation_replaced(tmp_path):
    """0.2 wrote a task and its realisation under one source key, and then could not load the file."""
    from tirzah.experimental import consumer

    old = _v2_workspace()
    path = tmp_path / "semantic.json"
    semantic = consumer.open_json(path, administrator="jethro-host")
    pinned = {}

    def write(key, body, prior=None):
        with semantic.edit("jethro-host", semantic.revision("jethro-host", "jethro")) as change:
            text = json.dumps(body, sort_keys=True, separators=(",", ":"))
            pinned[key] = change.source(key, "jethro", text, prior=prior)

    for collection in ("tasks", "results", "executions", "realisations"):
        for key, record in old[collection].items():
            source = f"src-{record.get('id') or key}"
            write(source, {"collection": collection, "record": record}, pinned.get(source))
    write("src-event-1", {"collection": "events", "record": old["events"][0]})
    items = [{"key": key, "revision": ref.revision} for key, ref in pinned.items()]
    write("src-manifest-0", {"items": items})
    write("src-workspace", {"schema": old["schema"], "revision": 7,
                            "manifests": [{"key": "src-manifest-0", "revision": 1}]})

    report = import_workspace(path, TirzahStore(tmp_path / "log"))
    assert report["recovered"] == ["tasks:task-a"]
    assert report["source_revision"] == 7
    engine = Engine(TirzahStore(tmp_path / "log"))
    assert engine.get_task("task-a")["statement"] == "A."
    assert engine.realisation("task-a")["status"] == "realised"
    assert "recovered" in engine.store.load()["events"][-1]["reason"]
