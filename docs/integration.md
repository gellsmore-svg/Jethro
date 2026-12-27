# Integration contract

This is the consumer contract used to integrate Jethro with Abigail and Noah. Abigail consumes a pinned Jethro revision and Noah presents the resulting projections through Abigail. Jethro does not import either product, call a model or run work on its own. The examples and migration notes below document the development of that contract.

`jethro contract` prints the machine-readable form, `jethro.public.v4`. Within that version, fields may be added and are not removed or given another meaning.

## Abigail

Abigail decides what is pertinent, what a change means and which task is meant. Jethro records what Abigail says, and relates it to what others have said.

| Abigail needs to | `Engine` | What it records |
|---|---|---|
| discover relevant tasks | `project(view, participant, intent, circumstances)` | nothing |
| find tasks that may be the one it has in mind | `task_candidates` | nothing |
| say which task it means, or establish one | `establish_task(identity=...)`, `settle_identity` | the judgement and its reason; a new task that nobody has undertaken |
| recommend a task to a person | `propose_for`, or `establish_task(identity="proposes")` | a recommendation, never the person's commitment |
| undertake a task | `undertake`, `begin`, `pause`, `resume`, `release` | Abigail's own commitment and execution |
| record what was done and produced | `record_process_run`, `record_result` | evidence; neither says that it is enough |
| say for what a result is enough | `record_sufficiency`, `record_realisation` | a judgement for the intents named |
| reconsider after changed knowledge | `reconsider`, `reopen`, `confirm` | a contextual question, and its answer |
| relate a task to its own records | `rest_on` | a reference, never a copy |
| pass on what changed in its own store | `take_up`, `feed`, `unapplied`, `reconcile` | each change once, and how far it was read |
| react to an event once | `add_condition`, `apply_event(delivery_id=...)` | one effect, however often it is delivered |
| follow what changed in Jethro | `changes(after=...)` | nothing |
| open a reference | `look_up` | nothing |
| navigate | `navigate`, `explain`, `traverse`, `history` | nothing |

```python
made = engine.establish_task(
    "Check the data.", because="A reviewer asked.", intent="intent-publish", participant="participant-ada",
    arises_from="abigail:mind-3f9a21c4/question/q-17@3", delivery_id="mind-3f9a21c4-q-17-3",
)
if made["status"] == "undecided":
    ...  # look at made["candidates"], judge, and call again with an identity
```

What the caller must do:

- **Act only as itself.** Jethro records the participant it is given and does not authenticate it. A host that opens the engine with a `Caller` stops it from committing or reporting as anyone else. Abigail calls `undertake` for a person only when that person has said so.
- **Give a reason** for every change. Jethro refuses an empty one.
- **Name the context.** An assessment or a reconsideration without a participant, intent or circumstances applies everywhere.
- **Handle `store.conflict`** by repeating the operation. Do not save an old copy.
- **Do not derive a task's id from its wording.** Keep the id that `establish_task` returns. An id made from words gives a reworded task a second identity, and gives two tasks with the same words one.
- **Cite, do not copy.** `evidence` on an assessment or a reconsideration takes identifiers of Abigail's or Ed's records.

Errors are `JethroError` with a stable `code`. A malformed identifier raises `ValueError`.

One `Engine` belongs to one thread. Several programs may each open a `TirzahStore` on the same directory.

A program that does not hold an `Engine` uses `jethro.call(engine, operation, arguments)`, which takes and returns JSON. `tests/test_service.py` runs Abigail's whole side of the contract through it.

### References

Every reference has the form `authority[:instance]/kind/identifier[@revision]`, the contract `keturah.reference.v1`. Name the mind as the instance: the same identifier in two minds is two things. A reference that leaves the instance out is matched with neither, and `may_be` lists what it could mean.

### Changes and recovery

Abigail commits to its own store first. An interruption can always come before Jethro hears of it, and nothing locks both stores. This is safe:

1. Ask `feed(source)` how far Jethro has read. That is the position to go on from, and Abigail keeps no copy of it.
2. Read the changes after it. In Tirzah that is `log.changes(instance, position["revision"], commit=position["commit"])`.
3. Send them with `take_up(source, changes, after=..., through=log.position(instance))`. Read `log.position` before `log.changes`, and pass its revision as `through`, so that both describe one state.

Jethro saves what the changes did together with the new position. After a stop at any moment, starting again from step 1 gives the same result as if nothing had happened. If the answer was lost, the same run returns `applied: false`.

- **Order.** Give `follows`, the revision this one came after, or `counted=True` where revisions are whole numbers. Jethro compares revision identifiers in no other way. Without either, `current.order_known` is false.
- **Late or repeated.** A revision that is already known never moves the current one. A late one is kept, and asks again only if it brings evidence nobody has weighed.
- **Delivery ids.** One id names one change. Reusing it for other content raises `delivery.conflict`.
- **`feed.position`.** The run does not start where the last one ended. Read `feed` again.
- **`PositionLost` from Tirzah.** The log was restored, or replaced by another. Do not compare revision numbers to find this out, because a restored log can grow past the old number. Call `reconcile(source, current, position=...)` with the present revision of each thing. `unapplied` shows the difference first, and changes nothing.
- **After a restore, do not use a revision identifier again for other content.** Jethro cannot see that the content differs. Identifiers taken from the content avoid this.

`tests/fixtures/mind.py` is a complete consumer in about 100 lines. `tests/test_recovery.py` stops it between the two commits, during Jethro's, and after it.

### From `jethro.public.v2` or `v3`

| Before | Now |
|---|---|
| a result with no intent answered for every intent | it is `uncertain` for each; use `intents` or `holds_everywhere_because` |
| `reference_changed` took the last delivery as current | `follows` or `counted` gives the order; the result has `what` and `current` |
| the same evidence in new words asked again | it does not; `changed_understanding` does |
| `confirm` settled every ground | it still does, unless `resolves` names some |
| `abigail:memory:u-1@2` | `abigail:mind-3f9a21c4/memory/u-1@2`; the old form is read, without an instance |
| `held["realisations"][task]` from the store | `realisation(task, intent=...)`, `navigate`, or `look_up` |

Jethro 0.5 was put in place of 0.4 in a copy of Abigail's M3.8 branch (`cedc113`), to find what the change asks for:

- Jethro imports Keturah, so the pinned Keturah has to be importable before Jethro is.
- A stored reference has `authority` and `instance` where 0.4 had `owner`. Three lines in `tasks.py` read it. `navigate` and `look_up` give the whole reference as `ref`, without reading stored records.
- M3.8 writes a mind inside the identifier, `abigail:memory:mind-3f9a21c4/u-1@2`. Jethro reads it as `abigail:mind-3f9a21c4/memory/u-1@2` and returns that form.
- A stored ground can be a restatement, with `restates` set and no `position`. `navigate(task)["reconsiderations"]` gives the grounds that are still open.

Answers to the points Abigail's own notes leave to settle:

- **Circles.** Jethro stores a circle of waiting tasks and reports it. Abigail can go on refusing one among its questions.
- **Origin.** `rest_on(kind="arises_from")` holds the question's own reference, and survives rewording of the task.
- **One store or two.** Either. References carry exact revisions and do not need a shared store.
- **Who Abigail is.** One digital participant for each mind, bound by the host as the `Caller`.

## Noah

Noah can show Jethro without knowing how it stores anything. Three read-only documents are enough:

- `project` — a list for one person, intent or situation, with the reason each task is in it
- `navigate` — a card with typed identifiers for the task's intents, outcomes, participants, processes, evidence and related tasks, which are the links to follow
- `explain` — the answers a person asks for

`look_up` opens any typed reference a card contains, and names the owner of what is not here.

A view should show an `uncertain` outcome as a question to a person, not as done or to be done. It should keep a recommendation visibly different from a commitment, show a reconsidered outcome as a question rather than a failure, and show the reason beside the state.

Process identifiers are Deborah's: `definition_id`, `plan_id`, `steps`. Intent identifiers may be the same as an SCL Intent's. Jethro does not check that the SCL model has one.

## Tirzah

With `TirzahStore`, another component can follow Jethro's relationships in Tirzah. Entity names are `{collection}:{id}` in the instance `jethro`. The predicates are the relationship kinds and the references listed in `jethro/tirzah_store.py`. Treat them as read-only: only Jethro knows which records belong together.
