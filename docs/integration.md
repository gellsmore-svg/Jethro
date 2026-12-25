# Integration contract

This is what Abigail, and later Noah, can rely on. Neither is integrated in this version. Jethro does not import them, call a model or run on its own.

`jethro contract` prints the machine-readable form, `jethro.public.v3`. Within that version, fields may be added and are not removed or given another meaning.

## Abigail

Abigail decides what is pertinent and why. Jethro records what Abigail says, and relates it to what others have said.

| Abigail needs to | `Engine` | What it records |
|---|---|---|
| discover relevant tasks | `project(view, participant, intent, circumstances)` | nothing |
| establish a task from emerging information | `add_task(basis="inferred")`, `relate`, `set_pertinence`, together in `batch` | a task that nobody has undertaken |
| recommend a task to a person | `propose_for` | a recommendation, never the person's commitment |
| undertake a task | `undertake`, `begin`, `pause`, `resume`, `release` | Abigail's own commitment and execution |
| record evidence and execution | `record_process_run`, `record_realisation` | a run is evidence; only `record_realisation` says the outcome holds |
| reconsider after changed knowledge | `reconsider`, `reopen`, `confirm` | a contextual question, and its answer |
| react to an event once | `add_condition`, `apply_event(delivery_id=...)` | one effect, however often it is delivered |
| relate a task to its own records | `rest_on`, `reference_changed` | a reference, never a copy |
| record a result apart from its sufficiency | `record_result`, `record_sufficiency` | what was produced; for what it is enough |
| navigate | `navigate`, `explain`, `traverse`, `history` | nothing |

```python
with engine.batch():
    engine.add_task("Check the data.", task_id="task-check", basis="inferred", origin="A reviewer's question.")
    engine.relate("serves_intent", "task-check", "intent-publish", reason="Publishing needs sound data.")
    engine.set_pertinence("task-check", intent="intent-publish", status="pertinent", because="The reply is due.")
    engine.propose_for("task-check", "participant-ada", because="Ada knows the data.")
```

What the caller must do:

- **Act only as itself.** Jethro records the participant it is given and does not authenticate it. A host that opens the engine with a `Caller` stops it from committing or reporting as anyone else. Abigail calls `undertake` for a person only when that person has said so.
- **Give a reason** for every change. Jethro refuses an empty one.
- **Name the context.** An assessment or a reconsideration without a participant, intent or circumstances applies everywhere.
- **Handle `store.conflict`** by repeating the operation. Do not save an old copy.
- **Cite, do not copy.** `evidence` on an assessment or a reconsideration takes identifiers of Abigail's or Ed's records.

Errors are `JethroError` with a stable `code`. A malformed identifier raises `ValueError`.

One `Engine` belongs to one thread. Several programs may each open a `TirzahStore` on the same directory.

A program that does not hold an `Engine` uses `jethro.call(engine, operation, arguments)`, which takes and returns JSON. `tests/test_service.py` runs Abigail's whole side of the contract through it.

Answers to the points Abigail's own notes leave to settle:

- **Circles.** Jethro stores a circle of waiting tasks and reports it. Abigail can go on refusing one among its questions.
- **Origin.** `rest_on(kind="arises_from")` holds `abigail:question:agenda:cbo:17@3` unchanged, and survives rewording of the task.
- **One store or two.** Either. References carry exact revisions and do not need a shared store.
- **Who Abigail is.** One digital participant for each mind, bound by the host as the `Caller`.

## Noah

Noah can show Jethro without knowing how it stores anything. Three read-only documents are enough:

- `project` — a list for one person, intent or situation, with the reason each task is in it
- `navigate` — a card with typed identifiers for the task's intents, outcomes, participants, processes, evidence and related tasks, which are the links to follow
- `explain` — the answers a person asks for

A view should keep a recommendation visibly different from a commitment, show a reconsidered outcome as a question rather than a failure, and show the reason beside the state.

Process identifiers are Deborah's: `definition_id`, `plan_id`, `steps`. Intent identifiers may be the same as an SCL Intent's. Jethro does not check that the SCL model has one.

## Tirzah

With `TirzahStore`, another component can follow Jethro's relationships in Tirzah. Entity names are `{collection}:{id}` in the instance `jethro`. The predicates are the relationship kinds and the references listed in `jethro/tirzah_store.py`. Treat them as read-only: only Jethro knows which records belong together.
