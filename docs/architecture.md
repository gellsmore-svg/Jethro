# Architecture

Jethro 0.1.0 is a Python library and a command-line interface. It has no runtime dependencies. Deborah, Tirzah and Keturah are optional imports, used through their current public contracts and never modified by this repository.

The normative split with SCL, Abigail, Deborah, Hoglah and Tirzah is in [responsibility-boundary.md](responsibility-boundary.md).

## Workspace

One workspace is a JSON document, schema `jethro.workspace.v1`. The collections are tasks, participants, intents, outcomes, circumstances, results, relationships, pertinences, executions, realisations, conditions, definitions, runs and events.

A task has an id, a statement, a basis (`stated`, `inferred` or `recommended`), an origin note, and timestamps. It has no status field, no priority and no due date. `created_at` is provenance. The id matches `[A-Za-z][A-Za-z0-9_-]{0,79}` so the same token can be a Tirzah entity key.

`Engine` records facts. It does not invent tasks, call a model, or start work because a recommendation exists. Every change that alters meaning takes a non-empty reason. Events are append-only.

## Relationships

Two families matter.

Structural dependency is how the work is built. `depends_on` blocks until the target task's outcome is explicitly realised. `enables` is structural and blocks only when the caller sets `blocking`. `part_of` is composition and does not block. A task does not need a parent.

Process structure is not dependency. `conditional_branch` and `iterates_with` record a Deborah decision or loop without turning the branch or the body into an unconditional predecessor. Parallel children are an independent group plus a non-blocking `part_of`. Reading order is not a relationship.

The other kinds are purpose (`serves_intent`, `contributes_to_outcome`, `arises_from`), commitment (`proposed_for`, `undertaken_by`), realisation (`realised_by`, `evidenced_by`) and pertinence (`becomes_pertinent_when`, `reopens_when`). A condition whose effect is `become_unnecessary` is stored as `becomes_pertinent_when` with `detail.effect` set, because the vocabulary has no third pertinence kind.

## Pertinence, commitment, execution

Pertinence is a fact for a scope. The scope is `*`, a participant, or an intent. A new fact for the same task and scope retires the previous one and keeps it in history. Statuses are `potential`, `pertinent`, `deferred` and `unnecessary`. A participant view uses that participant's fact when one exists, otherwise `*`. An unscoped view prefers `pertinent`, then `deferred`, then `potential`, then `unnecessary`, if any active scope has that status. A task that is pertinent only to one participant therefore appears in an unscoped pertinent view.

`propose_for` does not undertake. `undertake` retires that participant's active proposal and keeps the history. `begin` requires an active `undertaken_by` for that participant and otherwise raises `authority.not_undertaken`. Beginning does not require a pertinence gate.

`record_process_run` stores the walk and an `evidenced_by` link with `establishes_outcome` false. It does not set realisation. `record_realisation` is the explicit statement that the outcome holds. It also meets conditions of kind `dependency_realised`. An unnecessary prerequisite does not meet a `depends_on`. Realising a task does not delete it.

## Projection

`project` computes membership. It does not copy the task. Each item carries the reasons it appears and four flags: `existing_task`, `inferred_potential`, `recommendation` and `established_commitment`. For one participant, recommendation and commitment describe that person. With no participant, both can be true when one person has undertaken the task and another has only been recommended it.

Views: `pertinent`, `proposed`, `undertaken`, `intent`, `shared`, `actionable`, `waiting`, `deferred`, `unnecessary`, `recent`. The intent view is tasks that `serves_intent` the given intent and are pertinent under the unscoped rule. Shared means at least two distinct participants across proposals and commitments. Actionable means pertinent, not realised, undertaken by the filtered participant (or by someone, if unfiltered), and free of unmet blocking dependencies. Waiting means pertinent, not realised, and blocked. Recent tasks are grouped from the event log, newest first, with the reasons on the events.

Dates are not consulted. A condition becomes pertinent, reopens, or becomes unnecessary when `apply_event` matches its kind and, when set, its name or ref.

## Deborah

`deborah_adapter` calls `parse_document`, `validate_document`, `document_to_plan` and `validate_plan` on a Cairn PROCESS, or `validate_plan` on a plan dictionary. Edges come from the AST when a process is present. A plan-dictionary edge is accepted as `depends_on` only when the parent construct is not `DECISION`, `ITERATE`, `RECURSE` or `PARALLEL`. The definition id is a consumer SHA-256 of the source text. Deborah's PROCESS export revision stays 1. Rebinding to another digest is explicit.

`run_definition` calls `interpret_plan` with `StubHandler`. The returned terminal is stored as evidence. It does not realise the outcome. See [deborah-limitations.md](deborah-limitations.md).

## Persistence and discovery

`JsonStore` is the standalone store: one JSON file, or memory when no path is given, replaced atomically. `TirzahStore` implements the same `load`/`save` pair. See [persistence.md](persistence.md).

`build_manifest` uses Keturah's `manifest` and `capability` when that package imports, and the same dictionary shape otherwise. The manifest is for discovery. It is not an MCP server and it does not authorise a call.

## Public surface

Callers that should not import internals use `Engine`, `JethroError`, the projection document `jethro.projection.v1`, the navigation card `jethro.navigation.v1`, and `jethro contract`. The card fields are listed in `jethro.contracts`. See [navigation.md](navigation.md).

Abigail's integration boundary is this public surface. Abigail may supply an inferred task (`basis` `inferred`) and an event. Jethro assigns no authority from that input. A future navigator reads cards and projections. It does not need the workspace layout.
