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


@pytest.mark.parametrize("kind", ["json", "tirzah"])
def test_a_real_0_3_workspace_opens_in_place_and_keeps_everything(tmp_path, kind):
    """The fixtures were written by Jethro 0.3.0, both from the same operations."""
    import re
    from pathlib import Path

    from jethro.engine import Engine
    from jethro.migration import open_store, settled_elsewhere

    fixtures = Path(__file__).parent / "fixtures"
    if kind == "json":
        path = tmp_path / "w.json"
        path.write_bytes((fixtures / "workspace-0.3.json").read_bytes())
        path.with_name("w.json.bak").write_text("from an earlier version")
    else:
        pytest.importorskip("tirzah.record_log")
        path = tmp_path / "log"
        path.mkdir()
        (path / "records.jsonl").write_bytes((fixtures / "log-0.3.records.jsonl").read_bytes())
    engine = Engine(open_store(path))
    before = engine.store.load()
    assert before["schema"] == "jethro.workspace.v5"
    written = set(re.findall(r"event-[0-9a-f]{16}", next(fixtures.glob(f"{'workspace' if kind == 'json' else 'log'}-0.3*")).read_text()))
    assert {event["id"] for event in before["events"]} == written and len(written) == 34
    assert before["revision"] == open_store(path).load()["revision"]
    ship, keep = {"intent": "intent-ship"}, {"intent": "intent-archive"}
    # 0.3 closed the shipping question with a result for the archive. That is kept as it was, and pointed out.
    # Whether the archive's result suffices for shipping was never said, and 0.5 does not say it either.
    assert engine.realisation("task-a", **ship)["status"] == "uncertain"
    assert {(row["task_id"], row["scope"]) for row in settled_elsewhere(before)} == {
        ("task-a", "intent-ship"), ("task-a", "intent-archive"),
    }
    note = next(row for row in engine.navigate("task-c", **ship)["reconsiderations"] if row["scope"] == "intent-ship")
    assert (note["because"], note["evidence"], note["path"]) == ("Doubt.", ["finding-1"], ["task-a", "task-b", "task-c"])
    # The evidence 0.3 dropped can be given again.
    again = engine.reconsider("task-a", because="Doubt.", evidence=["finding-2"], **ship)
    assert {row["task_id"]: row["evidence"] for row in again} == {
        "task-a": ["finding-2"], "task-b": ["finding-1", "finding-2"], "task-c": ["finding-1", "finding-2"],
    }
    assert engine.realisation("task-a", **keep)["status"] == "uncertain"
    engine.confirm("task-b", because="It holds.")
    fresh = Engine(open_store(path))
    after = fresh.store.load()
    assert after == engine.store.load()
    assert after["events"][:34] == before["events"]
    for name in ("tasks", "participants", "intents", "results", "executions", "relationships"):
        for key, record in before[name].items():
            assert after[name][key] == record or name == "relationships"
    if kind == "json":
        assert path.with_name("w.json.bak").read_text() == "from an earlier version"
        assert path.with_name("w.json.bak2").read_bytes() == (fixtures / "workspace-0.3.json").read_bytes()
    else:
        assert fresh.store.verify()["matches"]
        # Relationships recorded before 0.4 can be followed by the one predicate too.
        assert [item["task_id"] for item in fresh.store.affected("tasks", "task-a")["items"]] == ["task-b", "task-c"]
        assert fresh.store.affected("tasks", "task-a")["items"][1]["reached_from"] == ["task-b"]
        assert fresh.store.load_at(before["revision"]) == before


@pytest.mark.parametrize("kind", ["json", "tirzah"])
def test_a_real_0_4_workspace_opens_in_place_and_says_what_it_does_not_know(tmp_path, kind):
    """The fixtures were written by Jethro 0.4.0, whose replayed notice had moved the known revision."""
    from pathlib import Path

    from jethro.engine import Engine
    from jethro.migration import open_store, sufficiency_uncertain

    fixtures = Path(__file__).parent / "fixtures"
    if kind == "json":
        path = tmp_path / "w.json"
        path.write_bytes((fixtures / "workspace-0.4.json").read_bytes())
    else:
        pytest.importorskip("tirzah.record_log")
        path = tmp_path / "log"
        path.mkdir()
        (path / "records.jsonl").write_bytes((fixtures / "log-0.4.records.jsonl").read_bytes())
    engine = Engine(open_store(path))
    before = engine.store.load()
    ship = {"intent": "intent-ship"}

    # 0.4 took a general result as sufficient for every intent. That was never said.
    assert sufficiency_uncertain(before) == [
        {"task_id": "task-downstream", "intents": ["intent-ship"]},
    ]
    assert engine.realisation("task-ship-only", **ship)["status"] == "realised"
    assert engine.realisation("task-general", **ship)["status"] == "realised"
    # The four revisions are kept. Nobody had stated their order, so none is called current with certainty.
    held = engine.look_up("abigail:memory:u-1")
    assert {row["revision"] for row in held["revisions"]} == {"1", "2", "3", "7"}
    assert held["ref"] == "abigail/memory/u-1" and not held["record"]["order_known"]
    assert held["record"]["could_be"] == ["1", "2", "3", "7"]
    # Those who know complete it: whose memory it is, and that its revisions are counted.
    engine.state_instance("abigail", "mind-1", because="One mind used this workspace.")
    assert engine.state_history("abigail:mind-1/memory/u-1", ["1", "2", "3", "7"], because="Its history.")["revision"] == "7"
    # What was delivered once is still known to have been delivered.
    again = engine.reference_changed("abigail:memory:u-1@3", because="Corrected again.", delivery_id="d3")
    assert again["what"] == "repeated" and again["current"]["revision"] == "7"
    # Every wording can still be read, by its number.
    assert [engine.task_at("task-general", number)["statement"] for number in (1, 2, 3)] == [
        "Do general.", "Check the figures.", "Check every figure."]
    engine.confirm("task-everywhere", because="Counted again.")
    after = Engine(open_store(path)).store.load()
    assert after == engine.store.load()
    assert after["events"][:len(before["events"])] == before["events"]
    for name in ("tasks", "results", "executions", "grounds", "runs"):
        assert {key: after[name][key] for key in before[name]} == before[name]
    if kind == "tirzah":
        assert Engine(open_store(path)).store.verify()["matches"]


def test_a_copy_reports_what_nobody_has_judged(tmp_path):
    from pathlib import Path

    from jethro.migration import import_workspace
    from jethro.store import JsonStore

    source = Path(__file__).parent / "fixtures" / "workspace-0.4.json"
    told = import_workspace(source, JsonStore(tmp_path / "w.json"))
    assert {"task-downstream"} <= {row["task_id"] for row in told["sufficiency_uncertain"]}
    assert "task-everywhere" not in {row["task_id"] for row in told["sufficiency_uncertain"]}
