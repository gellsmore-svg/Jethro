# Navigation

There is no graphical interface in this version. A future navigator, including Mahlah or Abigail, can read these documents without opening the store.

A projection (`jethro.projection.v2`) is a view. The request can name a participant, an intent and circumstances. Each item is `jethro.projected-task.v2`: the task id, the current statement, the basis, the reasons the task is in the view, the distinction flags, pertinence for that context, standing, and an actionability report. The id is the task. The item is not a second record.

Each item also has:

- `aspects` — what is true of the task in this context, each with its reasons: pertinent, potentially pertinent, deferred, pertinence disputed, suggested, undertaken, actionable, in progress, blocked, realised, sufficiency uncertain, requires reconsideration, no longer pertinent. Several usually hold together.
- `by_intent` — for each intent the task serves or was assessed for: pertinence, degree, reasons, and whether the outcome holds there.
- `factors` — what bears on its relative priority, such as degree, consequence, who waits for it, and what blocks it. Each names the record it comes from. There is no score. For an order, see [priority](priority.md). `Engine.compare` puts the factors of several tasks side by side and says where they differ.

A view can be narrowed by `outcome`, `related_to`, `relationship`, `evidence` and `relies_on`, separately or together. `narrowed_by` repeats what was asked, and `total` counts the tasks before `limit`.

Views include `all`, `pertinent`, `proposed`, `undertaken`, `intent`, `shared`, `involved`, `actionable`, `attention`, `ready`, `in_progress`, `waiting`, `blocked`, `realised`, `uncertain`, `deferred`, `reconsideration`, `unnecessary`, `superseded` and `recent`.

`shared` means at least two participants have undertaken the task. `involved` also includes recommendations. `attention` is what needs a participant now. An intent view does not inherit pertinence that belongs only to another intent.

A card (`jethro.navigation.v2`) is one task. `jethro contract` lists the fields. They include:

- `task` — id, reference, wording revision, statement, basis, origin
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
- `history` — the latest events for this task, oldest first; `history_total` counts them all
- `historical_outcomes` — the latest changes of outcome standing, including earlier realisations; `historical_outcomes_total` counts them all
- `sufficiency` — for each context with a conclusion: the result it rests on, and `holds_everywhere_because` where that was said
- `references` — things other components own, with the revision relied on, the aspects and context it is relied on for, and `changed_since` when another revision is now current. When `order_known` is false, it may not be the current one
- `aspects`, `by_intent`, `factors` — as in a projection
- `realisation` — the realisation record, with its own identity
- `reconsiderations` — open notices, each with its grounds, origin, whole path, context and the settlements made for narrower contexts, and `applies` for the context asked about
- `affects` — tasks whose outcomes rely on this one, with how far away each is and through which tasks
- `succession` — predecessors, successors, recurrence, and whether it is reopened
- `conditions` — event conditions and whether they are waiting, met, retired or cancelled
- `dependency_dissonance` — blocking cycles and their paths
- `evidence` — runs and results, with `establishes_outcome`
- `arose_from` — circumstances

An explanation (`jethro.explanation.v1`) answers a participant's questions about one task: why it exists, whose intent it serves, why it is pertinent now and to whom, who has undertaken it and who has only been recommended it, what is happening, what prevents progress, what evidence establishes realisation, what changed, and what it may affect. Every answer comes from recorded facts. An empty answer means nothing is recorded.

Cards, explanations and projections all take a participant, an intent and circumstances. A card holds the latest 100 history entries unless `history_limit` says otherwise. `Engine.history` pages the rest.

`jethro navigate TASK` prints a card and `jethro explain TASK` prints an explanation. `jethro project VIEW` prints a projection. The CLI can also record a participant, an intent, pertinence, an undertaking, a start, a realisation, a reopening, a reconsideration, a confirmation, a recommendation, a reference, a changed reference and a relationship. `jethro call OPERATION JSON` runs any operation of the contract. `--as PARTICIPANT` says who is running the command. `jethro demo` prints the collaborative introduction.

`examples/collaboration-sample.json` is one run of that demonstration. Relationship and event ids in the sample are allocated per run. The task ids are stable. Treat the sample as a shape, and re-run `jethro demo` for a live workspace.

`look_up` follows any reference. For this workspace's own records it returns the record, and for a task at a revision it returns the wording then. For a thing another component owns, it returns what Jethro knows of it and the tasks that refer to it, and `ask` names the owner. It answers `held: false` for a thing that is not here. Following a reference gives no access that the caller did not have.

The manifest operations `inspect_task`, `explain_task` and `project_tasks` name these documents. Listing them does not invoke them.
