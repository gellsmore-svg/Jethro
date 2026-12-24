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
