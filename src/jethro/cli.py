"""Everyday inspection of a Jethro workspace."""

from __future__ import annotations

import argparse
import json
import sys

from jethro.contracts import public_contract
from jethro.engine import Engine
from jethro.errors import JethroError
from jethro.store import JsonStore


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="jethro", description="Project and inspect relational tasks.")
    parser.add_argument("--store", default="jethro.json", help="workspace JSON path")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("init", help="create an empty workspace")
    task = sub.add_parser("task", help="record or inspect a task")
    task_sub = task.add_subparsers(dest="task_command", required=True)
    add = task_sub.add_parser("add")
    add.add_argument("statement")
    add.add_argument("--basis", default="stated", choices=["stated", "inferred", "recommended"])
    add.add_argument("--id")
    show = task_sub.add_parser("show")
    show.add_argument("task_id")

    participant = sub.add_parser("participant", help="record a participant")
    participant_sub = participant.add_subparsers(dest="participant_command", required=True)
    participant_add = participant_sub.add_parser("add")
    participant_add.add_argument("participant_id")
    participant_add.add_argument("name")
    participant_add.add_argument("kind", choices=["human", "digital_mind", "other"])

    intent = sub.add_parser("intent", help="record an intent")
    intent_sub = intent.add_subparsers(dest="intent_command", required=True)
    intent_add = intent_sub.add_parser("add")
    intent_add.add_argument("intent_id")
    intent_add.add_argument("statement")

    pertinence = sub.add_parser("pertinence", help="record a contextual pertinence assessment")
    pertinence.add_argument("task_id")
    pertinence.add_argument("--status", required=True, choices=["potential", "pertinent", "deferred", "unnecessary"])
    pertinence.add_argument("--because", required=True)
    pertinence.add_argument("--scope", default="*")
    pertinence.add_argument("--participant")
    pertinence.add_argument("--intent")
    pertinence.add_argument("--degree")

    undertake = sub.add_parser("undertake", help="record a commitment")
    undertake.add_argument("task_id")
    undertake.add_argument("participant_id")
    undertake.add_argument("--because", required=True)

    begin = sub.add_parser("begin", help="record that a participant began work")
    begin.add_argument("task_id")
    begin.add_argument("participant_id")
    begin.add_argument("--because", required=True)

    realise = sub.add_parser("realise", help="record an explicit outcome")
    realise.add_argument("task_id")
    realise.add_argument("--summary", required=True)
    realise.add_argument("--because", required=True)

    reopen = sub.add_parser("reopen", help="reconsider a realised task")
    reopen.add_argument("task_id")
    reopen.add_argument("--because", required=True)

    relate = sub.add_parser("relate", help="record a relationship")
    relate.add_argument("kind")
    relate.add_argument("source")
    relate.add_argument("target")
    relate.add_argument("--reason", required=True)
    relate.add_argument("--blocking", action="store_true")

    project = sub.add_parser("project", help="print one view")
    project.add_argument("view")
    project.add_argument("--participant")
    project.add_argument("--intent")

    navigate = sub.add_parser("navigate", help="print a navigation card")
    navigate.add_argument("task_id")
    navigate.add_argument("--participant")

    inspect = sub.add_parser("deborah", help="inspect a Cairn process without copying it into tasks")
    inspect.add_argument("path")

    sub.add_parser("demo", help="run the collaborative introduction scenario")
    sub.add_parser("contract", help="print the public JSON contract")

    args = parser.parse_args(argv)
    try:
        if args.command == "demo":
            from jethro.scenario import run_scenario
            _print(run_scenario(Engine(JsonStore(), clock=_clock())))
            return 0
        if args.command == "contract":
            _print(public_contract())
            return 0
        if args.command == "deborah":
            from jethro.deborah_adapter import load_document
            text = open(args.path, encoding="utf-8").read()
            definition = load_document(text, source_label=args.path)
            _print({
                "plan_id": definition["plan_id"],
                "plan_revision": definition["plan_revision"],
                "process_name": definition["process_name"],
                "content_sha256": definition["content_sha256"],
                "groups": definition["structure"]["groups"],
                "suppressed_plan_dependencies": definition["structure"]["suppressed_plan_dependencies"],
                "accepted_edges": [edge for edge in definition["structure"]["edges"] if edge["accepted"]],
                "gaps": definition["gaps"],
            })
            return 0
        engine = Engine(JsonStore(args.store))
        if args.command == "init":
            engine.store.save(engine.store.load())
            print(args.store)
            return 0
        if args.command == "task" and args.task_command == "add":
            _print(engine.add_task(args.statement, task_id=args.id, basis=args.basis, origin="recorded from the CLI"))
            return 0
        if args.command == "task" and args.task_command == "show":
            _print(engine.navigate(args.task_id))
            return 0
        if args.command == "participant" and args.participant_command == "add":
            _print(engine.add_participant(args.participant_id, args.name, args.kind))
            return 0
        if args.command == "intent" and args.intent_command == "add":
            _print(engine.add_intent(args.intent_id, args.statement))
            return 0
        if args.command == "pertinence":
            kwargs = {"scope": args.scope, "status": args.status, "because": args.because, "basis": "stated"}
            if args.participant or args.intent:
                kwargs.pop("scope")
                kwargs["participant"] = args.participant
                kwargs["intent"] = args.intent
            if args.degree:
                kwargs["degree"] = args.degree
            _print(engine.set_pertinence(args.task_id, **kwargs))
            return 0
        if args.command == "undertake":
            _print(engine.undertake(args.task_id, args.participant_id, because=args.because))
            return 0
        if args.command == "begin":
            _print(engine.begin(args.task_id, args.participant_id, because=args.because))
            return 0
        if args.command == "realise":
            _print(engine.record_realisation(args.task_id, summary=args.summary, because=args.because))
            return 0
        if args.command == "reopen":
            _print(engine.reopen(args.task_id, because=args.because))
            return 0
        if args.command == "relate":
            blocking = True if args.blocking else None
            _print(engine.relate(args.kind, args.source, args.target, reason=args.reason, blocking=blocking))
            return 0
        if args.command == "project":
            _print(engine.project(args.view, participant=args.participant, intent=args.intent))
            return 0
        if args.command == "navigate":
            _print(engine.navigate(args.task_id, participant=args.participant))
            return 0
    except (JethroError, OSError, ValueError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    parser.error(f"unhandled command {args.command}")
    return 2


def _print(payload) -> None:
    json.dump(payload, sys.stdout, ensure_ascii=False, indent=2, sort_keys=True)
    sys.stdout.write("\n")


def _clock():
    count = {"n": 0}

    def tick() -> str:
        count["n"] += 1
        return f"2026-12-24T00:00:00.{count['n']:06d}+00:00"

    return tick


if __name__ == "__main__":
    raise SystemExit(main())
