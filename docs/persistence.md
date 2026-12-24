# Persistence

`JsonStore` is the store to use. It keeps one workspace document. With a path, it writes a temporary file and replaces the target. Without a path, it keeps the document in memory. There is no second database.

`TirzahStore` implements the same `load` and `save` pair on Tirzah's experimental consumer, API version 1. The consumer defines entities, grounded assertions and revisions. It does not define a task. Jethro chooses the type tokens `item` and `record`, the relation names from its own vocabulary, and a contract named `relations` in scope `jethro`. The canonical workspace is the text of source `src-journal`. Assertions of kind `described_by` ground each item. A relationship is asserted only when both ends are items in the workspace collections that Tirzah is asked to mirror: tasks, participants, intents, outcomes, circumstances, results and definitions. Conditions and process runs are not items. Their links stay in the journal. `work` records are not used. A finished job is not an outcome.

The experimental contract, as implemented, limits a source to 64 KiB, a mapping to 32 assertions, a transaction to 32 operations, and a mapping closure to 128 records. Jethro raises `tirzah.bounds` when the journal or the assertion count would exceed those limits, and when a loaded mapping is `partial`. The local JSON store has none of those limits. A caller who outgrows the experiment uses `JsonStore`.

Loading checks that every task id is an `item` entity and that every projected relationship has an active assertion. A mismatch raises `tirzah.divergence`. The administrator is `jethro-host`. A reader principal `jethro-reader` is granted read on the scope. The adapter does not grant export.

Nothing in either store runs on a timer.
