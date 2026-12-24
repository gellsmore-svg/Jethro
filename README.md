# Jethro

Jethro represents, relates and projects tasks for people and digital participants who act on their own. It keeps what is to be accomplished, why, by whom, in what context, and how the tasks relate.

It is not a task list, a workflow engine, a calendar, or a job queue. A recommendation is not a commitment. A completed process walk is not an outcome. The same task can appear in several views without being copied.

The name recalls Jethro's advice in Exodus 18: distribute the work, and do not make one person the only judge of every case.

This repository is usable on its own. It can later sit in the Abigail suite. It does not import Abigail, and it does not modify Abigail, Deborah, Tirzah, SCL, Mahlah, Hoglah or Keturah.

## Install

Python 3.11 or newer. There are no runtime dependencies.

```bash
python3 -m venv .venv
. .venv/bin/activate
pip install -e ".[dev]"
```

Deborah, Tirzah and Keturah are optional. Point `PYTHONPATH` at their `src` directories when you want those adapters. Tests skip the optional cases when the import is missing.

```bash
export PYTHONPATH="/path/to/Deborah/src:/path/to/Tirzah/src:/path/to/Keturah/src"
pytest
jethro demo
```

## Quickstart

```bash
jethro init
jethro task add "Draft the note." --id task-note
jethro navigate task-note
jethro contract
```

With Deborah on `PYTHONPATH`:

```bash
jethro deborah examples/shape-specification.cairn.md
jethro demo
```

`demo` runs the collaborative introduction in memory. It does not write a workspace file and it does not call a model.

The library entry is `jethro.Engine`. Errors are `jethro.JethroError` with a stable `code`.

## Layout

- `src/jethro/` — engine, projection, Deborah adapter, stores, CLI
- `docs/responsibility-boundary.md` — what Jethro owns, and what it leaves to SCL, Abigail, Deborah, Hoglah and Tirzah
- `docs/architecture.md` — workspace, relationships, pertinence, projection
- `docs/deborah-limitations.md` — gaps found in the current Deborah contracts, and the smallest extensions worth making there
- `docs/persistence.md` — local JSON, and the Tirzah consumer adapter
- `docs/navigation.md` — cards and projections for a future navigator
- `examples/shape-specification.cairn.md` — the process the demonstration binds
- `knowledge/` and `.scl/` — the product IOMR. Proposal `proposal-e5c02ff6d7ed1908160a2de5` is valid and unapproved. Canonical records stay empty until a reviewer approves it. `product_ready` is false.

## Tests

```bash
pytest
```

The Deborah tests call `parse_document`, `validate_document`, `document_to_plan`, `validate_plan` and `interpret_plan` in the Deborah checkout. They do not simulate a plan format.
