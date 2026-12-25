"""A small stand-in for a digital mind. It keeps its own Tirzah log and tells Jethro what changed.

It follows the consumer contract in ``docs/integration.md`` and nothing else.
Run as a program it can be stopped dead at a named moment:

    python mind.py DIRECTORY STOP

``STOP`` is ``after-own-commit``, ``before-jethro-commit``, ``after-jethro-commit`` or ``never``.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

from jethro import Caller, Engine
from jethro.migration import open_store
from tirzah.record_log import PositionLost, RecordLog

MIND, SOURCE = "mind", "abigail:mind-1"
BY = {"authority": "abigail", "provenance": {"source": "test"}}


def own_log(root: Path) -> RecordLog:
    return RecordLog.open(root / "mind")


def host(root: Path) -> Engine:
    return Engine(open_store(root / "jethro"), caller=Caller("participant-mind", "the host runs this mind"))


def believe(log: RecordLog, name: str, text: str) -> None:
    """A new understanding, or a revision of one. The assertion's own identifier is the revision."""
    held = log.query_assertions(MIND, subject_id=name, predicate="says").rows
    if held:
        number = int(held[0]["assertion_id"].rpartition("@")[2]) + 1
        log.supersede(MIND, held[0]["assertion_id"], replacement_id=f"{name}@{number}", literal=text,
                      epistemic_class="inferred", **BY)
    else:
        log.put_entity(MIND, name, "memory", {}, **BY)
        log.add_assertion(MIND, f"{name}@1", subject_id=name, predicate="says", literal=text,
                          epistemic_class="inferred", **BY)


def current(log: RecordLog) -> dict[str, str]:
    return {
        f"{SOURCE}/memory/{row['subject_id']}": row["assertion_id"].rpartition("@")[2]
        for row in log.query_assertions(MIND, predicate="says").rows
    }


def tell(log: RecordLog, engine: Engine, stop: str = "never") -> dict:
    """Read on from where Jethro says it is, and bring what changed since."""
    seen, now = engine.feed(SOURCE)["position"], log.position(MIND)
    try:
        if seen is None:
            raise PositionLost("nothing was read yet")
        rows = log.changes(MIND, seen["revision"], through=now["revision"], commit=seen["commit"])["assertions"]
    except (PositionLost, ValueError):
        return engine.reconcile(SOURCE, current(log), position=now, because="The mind's changes were read whole.")
    changes = [{"operation": "reference_changed", "arguments": {
        "reference": f"{SOURCE}/memory/{row['subject_id']}@{row['assertion_id'].rpartition('@')[2]}",
        "follows": row["supersedes"].rpartition("@")[2], "because": f"It now reads: {row['literal']}",
        "delivery_id": f"mind-1-{row['assertion_id'].replace('@', '-')}",
    }} for row in rows if row["supersedes"]]
    if stop == "before-jethro-commit":
        engine.store.save = lambda workspace: os._exit(9)
    told = engine.take_up(SOURCE, changes, after=seen, through=now)
    if stop == "after-jethro-commit":
        os._exit(9)
    return told


if __name__ == "__main__":
    root, stop = Path(sys.argv[1]), sys.argv[2]
    log = own_log(root)
    believe(log, "u-1", "The second reading.")
    believe(log, "u-1", "The third reading.")
    if stop == "after-own-commit":
        os._exit(9)
    print(json.dumps(tell(log, host(root), stop)))
