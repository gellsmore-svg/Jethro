# Navigation

There is no graphical interface in this version. A future navigator, including Mahlah, can read two documents.

A projection (`jethro.projection.v1`) is a view. Each item is `jethro.projected-task.v1`: the task id, the current statement, the basis, the reasons the task is in the view, the four distinction flags, and an actionability report. The id is the task. The item is not a second record.

A card (`jethro.navigation.v1`) is one task:

- `task` — id, statement, basis, origin
- `purpose` — intents and outcomes it serves
- `participants` — proposed or undertaken, with the reason
- `related_tasks` — other task relationships, including incoming ones
- `realising_process` — the first active binding, or null
- `realising_processes` — every active binding
- `dependencies` — blocking dependencies and whether each is met
- `enabling` — outgoing `enables` links
- `pertinence` — every active scope
- `actionability` — actionable, waiting, deferred, unnecessary, and because
- `history` — events for this task
- `evidence` — runs and results, with `establishes_outcome`
- `arose_from` — circumstances

`jethro navigate TASK` prints a card. `jethro project VIEW` prints a projection. `jethro demo` prints the collaborative introduction, including cards for the review, the draft, the announcement, the name and the market survey.

`examples/collaboration-sample.json` is one run of that demonstration. Relationship and event ids in the sample are allocated per run. The task ids are stable. Treat the sample as a shape, and re-run `jethro demo` for a live workspace.

The manifest operations `inspect_task` and `project_tasks` name these two documents. Listing them does not invoke them.
