# Architecture

Jethro 0.2.0 is a Python library and a command-line interface. It has no runtime dependencies. Deborah, Tirzah and Keturah are optional imports. Jethro uses their public contracts at the revisions in `suppliers.lock.json`. It does not modify Abigail, and it does not integrate into Abigail's runtime.

The normative split with SCL, Abigail, Deborah, Hoglah and Tirzah is in [responsibility-boundary.md](responsibility-boundary.md).

## Workspace

One workspace is schema `jethro.workspace.v2`. The collections are tasks, participants, intents, outcomes, circumstances, results, relationships, pertinences, executions, realisations, conditions, definitions, runs, recurrences, deliveries, dissonances and events.

A task has an id, a statement, a basis (`stated`, `inferred` or `recommended`), an origin note, and timestamps. It has no status field, no priority and no due date. `created_at` is provenance. The id matches `[A-Za-z][A-Za-z0-9_-]{0,79}`.

`Engine` records facts. It does not invent tasks, call a model, or start work because a recommendation exists. Every change that alters meaning takes a non-empty reason. Events are append-only.

## Relationships

If A depends on B, A waits on B. B is the prerequisite.

`enables` records that A provides something which can make B possible. It does not block unless the caller sets `blocking`. A blocking enablement makes the enabled task wait. That is the same blocking rule as the inverse `depends_on`. Jethro does not also store a second `depends_on` for that edge.

`part_of` is composition and does not block. A task does not need a parent.

Process structure is not dependency. `conditional_branch` and `iterates_with` record a Deborah decision or loop without turning the branch or the body into an unconditional predecessor. Parallel children are an independent group plus a non-blocking `part_of`. When the export carries control, reading order is not copied into a task dependency.

A blocking cycle is stored and reported, and it is not deleted. The path and the relationship ids stay on a dissonance record with status `unresolved`. Retiring an edge in the path marks that dissonance `retired_edge`. An inactive edge, an `iterates_with` link, a `conditional_branch`, and a non-blocking `enables` are not treated as deadlocks.

The other kinds are purpose (`serves_intent`, `contributes_to_outcome`, `arises_from`), commitment (`proposed_for`, `undertaken_by`), contribution (`contributes_as`), realisation (`realised_by`, `evidenced_by`), pertinence (`becomes_pertinent_when`, `reopens_when`), succession (`succeeds`) and recurrence (`instance_of`).

## Pertinence

An assessment for one intent, participant and set of circumstances does not answer a different context.

The canonical scope is `*` when nothing is constrained. A bare participant or intent id is used when only that dimension is set. Otherwise the scope is `participant:{id}|intent:{id}|circumstances:{a+b}`. An assessment applies only when every constrained dimension matches the query. The most specific match wins. Two matches of equal specificity that disagree leave the status unresolved rather than calling the task pertinent. An unscoped view uses only `*` assessments. Circumstances on an assessment must be a subset of the query.

A degree, when present, is a qualitative phrase. It is not a number. Respects, when present, use Abigail's names: intentionality, consequentiality, dissonance, substantiation and discriminating_potential. The values are phrases. Unknown names are rejected. None of these are required.

## Commitment, execution and outcome

Pertinence, commitment, execution and outcome standing stay separate. A task can remain pertinent while it is in progress.

`propose_for` does not undertake. `undertake` retires that participant's active proposal and keeps the history. `begin` requires an active `undertaken_by` for that participant and otherwise raises `authority.not_undertaken`.

Two participants can execute one task without creating a second task identity. Each open execution belongs to one participant. A second open execution is recorded as unintentional redundancy unless its purpose is intentional repetition or its contribution is verification or collaborative work. A shared commitment is two undertakings, and a recommendation to several participants is not a shared commitment.

`record_process_run` stores the walk and an `evidenced_by` link with `establishes_outcome` false. It does not set realisation. `record_realisation` is the explicit statement that the outcome holds.

Reopening a task keeps the earlier realisation and makes the current standing subject to reconsideration. The task is actionable again. The historical evidence remains. A successor task and a recurring instance are new identities. `succeed` does not mark the earlier task superseded. `supersede` is explicit.

When a realised prerequisite is reopened, only its direct dependents whose current standing is realised move to reconsideration. Other completed work is left in place. An unnecessary prerequisite does not release a depender. A prerequisite that is not yet realised simply makes the depender wait again.

Standing labels can apply together. They are not one state machine. They include potentially pertinent, pertinent, recommended, undertaken, ready to begin, currently in progress, paused, waiting on dependency, deferred, subject to reconsideration, realised, unnecessary and superseded.

The attention view shows what needs a participant now, rather than everything related to that participant.

## Conditions

Retiring an event condition stops its later effect and keeps the historical record. Cancelling a condition does the same for its links. A recurring condition stays waiting and counts occurrences. A repeated event delivery does not apply the effect twice.

`rebind_process` checks the new binding before it retires the old one, then saves both changes together. A failed rebind leaves the previous binding.

## Deborah

`deborah_adapter` calls `parse_document`, `validate_document`, `document_to_plan` and `validate_plan`, or `validate_plan` on a plan dictionary. When the export carries `control`, containment and reading order come from that export. An older export is still read from the AST, and flattened control edges are not copied as task dependencies. The definition id used for binding is a consumer SHA-256 of the source text. Rebinding to another digest is explicit.

`run_definition` calls `interpret_plan` with `StubHandler`. The returned terminal is stored as evidence. It does not realise the outcome. See [deborah-limitations.md](deborah-limitations.md).

## Persistence and discovery

`JsonStore` is the standalone store: an append-only journal, or memory when no path is given. A save that was based on an older revision is refused. Each record is its own Tirzah source, and the standalone journal remains usable without Tirzah. See [persistence.md](persistence.md).

`build_manifest` uses Keturah's manifest contract when that package imports, and the same dictionary shape otherwise. The manifest is for discovery. It is not an MCP server and it does not authorise a call.

## Public surface

Callers that should not import internals use `Engine`, `JethroError`, `jethro.projection.v2`, `jethro.navigation.v2`, and `jethro contract` (`jethro.public.v2`). See [navigation.md](navigation.md).

Abigail's later integration boundary is this public surface. Abigail may supply an inferred task and an event. Jethro assigns no authority from that input. This version does not call Abigail.
