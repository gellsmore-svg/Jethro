# Architecture

Jethro 0.5.0 is a Python library and a command-line interface. It needs Keturah for the shared reference contract, which has no dependencies of its own. Deborah and Tirzah are optional imports. Jethro uses their public contracts at the revisions in `suppliers.lock.json`. It does not modify Abigail, and it does not integrate into Abigail's runtime.

The normative split with SCL, Abigail, Deborah, Hoglah and Tirzah is in [responsibility-boundary.md](responsibility-boundary.md).

## Workspace

One workspace is schema `jethro.workspace.v5`. The collections are tasks, participants, intents, outcomes, circumstances, references, known revisions, instances, results, relationships, pertinences, executions, realisations, conditions, definitions, runs, recurrences, deliveries, feeds, dissonances, reconsiderations, grounds, archives and events.

A task and its realisation are different records with different identities. The realisation holds the current standing and names its latest evidence. Its history is the events and results that refer to it, so no record contains a copy of the records before it. An event names records by identity, with their state and wording at that point.

An operation is one saved change. `Engine.batch` makes several operations one saved change. If an operation raises, or its save is refused, the workspace is put back as it was.

A task has an id, a statement, a `revision` that counts its wordings, a basis (`stated`, `inferred` or `recommended`), an origin note, and timestamps. It has no status field, no priority and no due date. `created_at` is provenance. The id matches `[A-Za-z][A-Za-z0-9_-]{0,79}`.

### Which task is meant

A task is its id. Two tasks can be worded alike, and one task can be reworded without becoming another. Jethro compares recorded facts and never concludes from them, or from wording, that two tasks are one.

`task_candidates` lists the tasks that share a wording, an earlier wording, an outcome or a reference with the work described, and says what differs. `establish_task` then records the caller's judgement, its `identity`:

| `identity` | What is recorded |
|---|---|
| `same` | nothing about the task; only that it was judged |
| `extends` | the same task, pertinent in another context too |
| `proposes` | the same task, suggested to another participant |
| `reopens` | the same task, taken up again |
| `distinct` | another task |
| `follows`, `supersedes` | another task, and how it relates to the first |
| `uncertain` | another task, with `may_be_same_as` to the first |

Without an `identity`, a new task is recorded only when there are no candidates. Otherwise nothing is recorded and the answer is `undecided`. `settle_identity` later resolves an uncertain pair. What one person undertook or concluded is not carried to the other task.

`Engine` records facts. It does not invent tasks, call a model, or start work because a recommendation exists. Every change that alters meaning takes a non-empty reason. Events are append-only.

## Relationships

If A depends on B, A waits on B. B is the prerequisite.

`enables` records that A provides something which can make B possible. It does not block unless the caller sets `blocking`. A blocking enablement makes the enabled task wait. That is the same blocking rule as the inverse `depends_on`. Jethro does not also store a second `depends_on` for that edge.

`part_of` is composition and does not block. A task does not need a parent.

Process structure is not dependency. `conditional_branch` and `iterates_with` record a Deborah decision or loop without turning the branch or the body into an unconditional predecessor. Parallel children are an independent group plus a non-blocking `part_of`. When the export carries control, reading order is not copied into a task dependency.

A blocking cycle is stored and reported, and it is not deleted. The path and the relationship ids stay on a dissonance record with status `unresolved`. Retiring an edge in the path marks that dissonance `retired_edge`. An inactive edge, an `iterates_with` link, a `conditional_branch`, and a non-blocking `enables` are not treated as deadlocks.

`rests_on` records that a task's outcome relies on something another component owns, such as an understanding, a decision or a requirement. `about` and `arises_from` relate the two without reliance. The thing is named by a reference and is never copied. A reliance, on a reference or on another task, can be narrowed to `aspects` of the thing and `within` a context. See [reconsideration.md](reconsideration.md).

The other kinds are purpose (`serves_intent`, `contributes_to_outcome`, `arises_from`), commitment (`proposed_for`, `undertaken_by`), contribution (`contributes_as`), realisation (`realised_by`, `evidenced_by`), pertinence (`becomes_pertinent_when`, `reopens_when`), succession (`succeeds`), recurrence (`instance_of`) and identity (`may_be_same_as`, `same_as`, `distinct_from`).

## Pertinence

An assessment for one intent, participant and set of circumstances does not answer a different context.

The canonical scope is `*` when nothing is constrained. A bare participant or intent id is used when only that dimension is set. Otherwise the scope is `participant:{id}|intent:{id}|circumstances:{a+b}`. An assessment applies only when every constrained dimension matches the query. The most specific match wins. Two matches of equal specificity that disagree leave the status unresolved rather than calling the task pertinent. An unscoped view uses only `*` assessments. Circumstances on an assessment must be a subset of the query.

A degree, when present, is a qualitative phrase. It is not a number. Respects, when present, use Abigail's names: intentionality, consequentiality, dissonance, substantiation and discriminating_potential. The values are phrases. Unknown names are rejected. None of these are required.

## Commitment, execution and outcome

Pertinence, commitment, execution and outcome standing stay separate. A task can remain pertinent while it is in progress.

`propose_for` does not undertake. `undertake` retires that participant's active proposal and keeps the history. `begin` requires an active `undertaken_by` for that participant and otherwise raises `authority.not_undertaken`.

Two participants can execute one task without creating a second task identity. Each open execution belongs to one participant. A second open execution is recorded as unintentional redundancy unless its purpose is intentional repetition or its contribution is verification or collaborative work. A shared commitment is two undertakings, and a recommendation to several participants is not a shared commitment.

`begin(joins=...)` says that one execution cooperates with another, and cooperation is not redundancy. Without it, executions are independent. `finish` ends one participant's execution and says nothing about the outcome. A result can name several executions, so a shared outcome is one result.

### Who did what

Six facts about people are kept apart:

| Fact | Where |
|---|---|
| whose thinking produced the task | `projected_by` on the task's origin |
| for whom it is pertinent | the participant in an assessment's context |
| who suggested it, and to whom | `proposed_for`, with `proposed_by` |
| who took it on, and who worked | `undertaken_by`, and one execution for each participant |
| who reported a result | `reported_by` on the result |
| who actually called | `by` on every event |

The last is known only when the host opens the engine with a `Caller`: a participant, and how the host established that. A bound caller commits, works and reports as itself, or for a participant who allows it, and otherwise raises `authority.caller`. No operation takes a caller as an argument. An engine opened without a caller records no `by`, and accepts the participants it is given, as before. Jethro does not authenticate anyone.

`record_process_run` stores the walk and an `evidenced_by` link with `establishes_outcome` false. It does not set realisation. `record_realisation` is the explicit statement that the outcome holds.

Four records answer four questions:

- **What was done?** An execution or a process run.
- **What did it produce, and what supports that?** A result, with its evidence. `record_result` writes one alone.
- **Is it enough, and for what?** A standing for one context, which names the result. `record_sufficiency` writes it. `record_realisation` writes the result and the standing together.
- **Is more work pertinent?** An assessment, which none of the others changes.

A standing recorded for one intent says nothing about another, and the task remains to be done there. A standing recorded for no intent holds in general. For a particular intent it is `uncertain`: a result exists, and nobody has said that it suffices there. An uncertain task is not actionable, because the work may be done, and what depends on it waits and says why.

One judgement can cover more: `intents` lists several, and `holds_everywhere_because` says why the result settles every one.

Reopening a task keeps the earlier realisation and makes the current standing subject to reconsideration. The task is actionable again. The historical evidence remains. A successor task and a recurring instance are new identities. `succeed` does not mark the earlier task superseded. `supersede` is explicit.

An unnecessary prerequisite does not release a depender. A prerequisite that is not yet realised simply makes the depender wait again.

## Reconsideration

Changed evidence makes it pertinent to ask whether a realisation still suffices. It does not show that the realisation is invalid.

`reconsider` raises that question for a task and for every realised task whose outcome relies on it, however far away. `reference_changed` raises it for everything that rests on a changed reference. `reopen` does the same as `reconsider` and also makes the task pertinent again. Only the reopened task's recorded standing changes, and only when no context is given. Every other task gets a notice, and its standing is computed from the notices that apply.

A reconsideration belongs to a participant, an intent, circumstances, or none of these. The same realisation can suffice in one context while it is reconsidered in another.

Reliance follows active blocking relationships, from prerequisite to dependent. A non-blocking `enables` does not carry it. A blocking relationship whose detail has `reliance: order_only` makes the dependent wait and does not carry reconsideration, because the dependent's outcome does not use the prerequisite's. A dependent that was never realised has nothing to reconsider, and a realised task beyond it is still reached.

What was asked, by whom and on what evidence is a ground, and a ground never changes. A notice refers to its grounds, and names its context, its origin and the way it was reached. A task has at most one open notice for one origin and context, whichever of several paths lead to it, so cycles and diamonds end. Further evidence joins the open notices as another ground, even in the same words. It adds no other notice, except on a task that had already been settled.

Evidence that was already given asks nothing new, in the same words or in others. The other words are kept as a restatement. Jethro does not read them, so the component that does can say otherwise: `changed_understanding` says why the same evidence now means something else, and `restates` says that other evidence comes to the same as an earlier ground.

The same words with no evidence are a repeat only while the question is open. Where that matters, give a `delivery_id`: it is applied once, and reusing it for something else raises `delivery.conflict`.

A decision settles the question asked in the same context:

- A result for one intent leaves the questions asked for other intents open.
- A question asked in general can be settled for one intent. It stays open for the rest, and the notice records the settlement.
- A decision that `resolves` some of the grounds leaves the others open.
- A decision with no context settles only questions asked in general, and not for an intent that has a judgement of its own. To settle the particular ones too, `holds_everywhere_because` has to say why the result applies to all of them.

A notice closes in one of three ways:

- `answered` — a new result was judged sufficient in that context. Tasks that rely on it keep their notices, because the result they relied on has been replaced.
- `confirmed` — `confirm` records that the existing realisation still suffices.
- `withdrawn` — every path from the origin now passes through a confirmed task, or the task was superseded. This is worked out for each ground, so an answer upstream removes only the reason it answers.

Reconsideration does not create a task. `succeed` does, when the work is different work.

Standing labels can apply together. They are not one state machine. They include potentially pertinent, pertinent, recommended, undertaken, ready to begin, currently in progress, paused, waiting on dependency, deferred, subject to reconsideration, realised, sufficiency uncertain, unnecessary and superseded.

The attention view shows what needs a participant now, rather than everything related to that participant.

## Conditions

Retiring an event condition stops its later effect and keeps the historical record. Cancelling a condition does the same for its links. A recurring condition stays waiting and counts occurrences. A repeated event delivery does not apply the effect twice.

`rebind_process` checks the new binding before it retires the old one, then saves both changes together. A failed rebind leaves the previous binding.

## Deborah

`deborah_adapter` calls `parse_document`, `validate_document`, `document_to_plan` and `validate_plan`, or `validate_plan` on a plan dictionary. When the export carries `control`, containment and reading order come from that export. An older export is still read from the AST, and flattened control edges are not copied as task dependencies. The definition id used for binding is a consumer SHA-256 of the source text. Rebinding to another digest is explicit.

`run_definition` calls `interpret_plan` with `StubHandler`. The returned terminal is stored as evidence. It does not realise the outcome. See [deborah-limitations.md](deborah-limitations.md).

## Persistence and discovery

`JsonStore` is the standalone store: an append-only journal, or memory when no path is given. A save that was based on an older revision is refused. `TirzahStore` keeps the workspace in a Tirzah record log. The authoritative Tirzah record is an append-only JSONL log, and the SQLite file is a derived index. The standalone journal remains usable without Tirzah. See [persistence.md](persistence.md).

`build_manifest` uses Keturah's manifest contract. The manifest is for discovery. It is not an MCP server and it does not authorise a call.

## Public surface

Callers that should not import internals use `Engine`, `JethroError`, `jethro.projection.v2`, `jethro.navigation.v2`, `jethro.explanation.v1`, and `jethro contract` (`jethro.public.v4`). `jethro.call` is the same surface as JSON. See [navigation.md](navigation.md).

Abigail's later integration boundary is this public surface, described in [integration.md](integration.md). Abigail may supply an inferred task and an event. Jethro assigns no authority from that input. This version does not call Abigail.
