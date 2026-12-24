# Navigation

There is no graphical interface in this version. A future navigator, including Mahlah or Abigail, can read two documents without opening the store.

A projection (`jethro.projection.v2`) is a view. The request can name a participant, an intent and circumstances. Each item is `jethro.projected-task.v2`: the task id, the current statement, the basis, the reasons the task is in the view, the distinction flags, pertinence for that context, standing, and an actionability report. The id is the task. The item is not a second record.

Views include `pertinent`, `proposed`, `undertaken`, `intent`, `shared`, `involved`, `actionable`, `attention`, `ready`, `in_progress`, `waiting`, `deferred`, `reconsideration`, `unnecessary`, `superseded` and `recent`.

`shared` means at least two participants have undertaken the task. `involved` also includes recommendations. `attention` is what needs a participant now. An intent view does not inherit pertinence that belongs only to another intent.

A card (`jethro.navigation.v2`) is one task. `jethro contract` lists the fields. They include:

- `task` — id, statement, basis, origin
- `purpose` — intents and outcomes it serves
- `participants` — proposed or undertaken, with the reason
- `contributions` — how a participant is contributing, and whether repetition is intentional
- `related_tasks` — other task relationships, including incoming ones
- `realising_process` and `realising_processes` — active bindings
- `dependencies` — blocking dependencies, whether each is met, and why
- `enabling` — outgoing `enables` links, including whether one blocks
- `pertinence` — active assessments, with context, respects, degree and evidence
- `standing` — the labels that apply together
- `executions` — one record per participant execution
- `actionability` — actionable, waiting, and because
- `history` — events for this task
- `historical_outcomes` — earlier realisation, kept when the task is reopened
- `succession` — predecessors, successors, recurrence, and whether it is reopened
- `conditions` — event conditions and whether they are waiting, met, retired or cancelled
- `dependency_dissonance` — blocking cycles and their paths
- `evidence` — runs and results, with `establishes_outcome`
- `arose_from` — circumstances

`jethro navigate TASK` prints a card. `jethro project VIEW` prints a projection. The CLI can also record a participant, an intent, pertinence, an undertaking, a start, a realisation, a reopening and a relationship. `jethro demo` prints the collaborative introduction.

`examples/collaboration-sample.json` is one run of that demonstration. Relationship and event ids in the sample are allocated per run. The task ids are stable. Treat the sample as a shape, and re-run `jethro demo` for a live workspace.

The manifest operations `inspect_task` and `project_tasks` name these two documents. Listing them does not invoke them.
