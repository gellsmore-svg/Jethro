# Persistence

`JsonStore` is the store that keeps Jethro independently usable. It keeps one workspace in memory and appends each committed change to a journal, schema `jethro.journal.v1`. A save carries the revision it read. A second writer that still holds the older revision is refused with `store.conflict`, so one update does not silently replace another. A torn final line is not a commit. The next open ignores it. A legacy single-document snapshot still loads, and the next save rewrites it as a journal. There is no second database inside Jethro.

`TirzahStore` implements the same `load` and `save` pair on Tirzah's experimental consumer, API version 1. The consumer defines sources, entities, grounded assertions and revisions. It does not define a task. Jethro chooses the type tokens `item` and `record`, the relation names from its own vocabulary, and a contract named `relations` in scope `jethro`.

Each task, participant, intention, relationship, execution, realisation, event and other record is its own source. A manifest names the exact source revisions that belong to one workspace revision. That manifest is published by updating `src-workspace`. An interrupted save that has not published the manifest leaves the previous revision in place. Load reads those exact revisions. It does not treat one selected mapping as the whole workspace.

Active relationships are also assertions between item entities, grounded by the relationship's source. `described_by` grounds each item in its record entity. `work` records are not used. A finished job is not an outcome. A selected mapping is one page of the graph, for a Tirzah reader. It is not a second copy of the workspace.

Per-source text stays within 64 KiB. One transaction stays within 32 operations, and Jethro writes in smaller chunks. One mapping page stays small enough that its closure stays within 128 records. A record that does not fit a Tirzah key of 80 characters raises `tirzah.bounds` before any write, as does a single record over 64 KiB. The JSON file cap is Tirzah's store cap, which is separate from those per-operation limits. The pinned Tirzah revision raises that file cap above one mebibyte. Jethro does not remove Tirzah's per-operation limits.

The administrator is `jethro-host`. A reader principal `jethro-reader` is granted read on the scope. The adapter does not grant export.

A 0.1 file that stored the whole workspace as `src-journal` is refused with `tirzah.divergence`. It is not silently imported.

Nothing in either store runs on a timer.
