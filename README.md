# Jethro

Jethro represents, relates and projects tasks for people and digital participants who act on their own. It keeps what is to be accomplished, why, by whom, in what context, and how the tasks relate.

It is not a task list, a workflow engine, a calendar, or a job queue. A recommendation is not a commitment. A completed process walk is not an outcome. The same task can appear in several views without being copied.

The name recalls Jethro's advice in Exodus 18: distribute the work, and do not make one person the only judge of every case.

Jethro is usable on its own and is also a supplier of [Abigail](https://github.com/gellsmore-svg/Abigail), which uses it to record and project the work that arises from understanding. [Noah](https://github.com/gellsmore-svg/Noah) presents that work and its relationships in a person's browser. Jethro does not import Abigail or Noah, call a model, or execute the work itself.

- **Use it as part of a Digital Mind:** [download the public Windows or Linux distribution](https://github.com/gellsmore-svg/Noah/releases). It includes the pinned Jethro revision and the rest of the mind's runtime.
- **Use it independently:** follow the developer installation below. Read the [integration contract](docs/integration.md) for consumers and the [supplier lock](suppliers.lock.json) for the exact revisions tested here.

The consumer chooses what a task means and why it is pertinent. Jethro preserves its identity, relationships, participant-specific recommendations and commitments, execution state, results, and reasons for reconsideration.

## Install

Python 3.11 or newer. The one runtime dependency is Keturah, for the reference contract that the suite shares.

```bash
python3 -m venv .venv
. .venv/bin/activate
pip install -e ".[dev]"
```

Deborah and Tirzah are optional at runtime. `python3 scripts/suppliers.py` fetches them into `.deps/`. Point `PYTHONPATH` at the revisions in `suppliers.lock.json` when you want those adapters.

```bash
export PYTHONPATH="/path/to/Deborah/src:/path/to/Tirzah/src:/path/to/Keturah/src"
pytest
jethro demo
```

`pytest -m 'not integration'` runs the standalone suite. The integration tests import the pinned revisions. GitHub Actions runs everything on Python 3.11 and 3.12. A missing or different checkout fails those tests. It is not reported as a skip. `JETHRO_DEBORAH`, `JETHRO_TIRZAH` and `JETHRO_KETURAH` can point at checkouts of those revisions.

## Quickstart

```bash
jethro init
jethro task add "Draft the note." --id task-note
jethro navigate task-note
jethro contract
```

`jethro.json` in the current folder is the default store. To keep the workspace in a Tirzah record log, with Tirzah on `PYTHONPATH`:

```bash
jethro --store work-log init --tirzah
jethro migrate jethro.json another-log --tirzah
jethro --store work-log verify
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
- `docs/deborah-limitations.md` — what Jethro reads from Deborah, including an export that carries control
- `docs/persistence.md` — the two stores, why Tirzah's record log was chosen, and moving from 0.2
- `docs/integration.md` — what Abigail and Noah can rely on, and how a consumer recovers after an interruption
- `docs/reconsideration.md` — how a change elsewhere reaches tasks
- `docs/report-0.5.md` — what 0.5 did, measured results, limits and open questions; earlier reports are beside it
- `benchmarks/run.py` — measures both stores; `benchmarks/results-0.5.0.json` is one run
- `suppliers.lock.json` — the Deborah, Tirzah and Keturah revisions the integration tests import
- `docs/navigation.md` — cards and projections for a navigator
- `examples/shape-specification.cairn.md` — the process the demonstration binds
- `knowledge/` and `.scl/` — the product IOMR. The working model is proposal `proposal-e5c02ff6d7ed1908160a2de5`, which validates. It records what this version does and what is still open. Approval is optional and is not waited for.

## Tests

```bash
pytest
```

The Deborah tests call `parse_document`, `validate_document`, `document_to_plan`, `validate_plan` and `interpret_plan` in the Deborah checkout. They do not simulate a plan format.
