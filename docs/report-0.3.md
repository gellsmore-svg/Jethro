# Jethro 0.3.0 report

2026-12-25

## Outcome

Jethro keeps its tasks in Tirzah's readable, append-only record log, with SQLite as a rebuildable index. Tasks and realisations have separate identities, history no longer grows on itself, a failed operation leaves nothing behind, and reconsideration reaches every realised task that relies on what changed. Abigail and Noah have a documented surface and are not integrated.

Two supplier pull requests must be merged before anyone can use this without the pinned branches: Tirzah 94 then 97, and Deborah 27.

## Findings and what was done

| Finding | Now | Regression test |
|---|---|---|
| A task and its realisation shared an identity in Tirzah. The first realisation made the workspace unreadable. | Every record is its own entity | `test_every_record_has_its_own_identity` |
| History exceeded the source limit after about 31 cycles | Steady growth over 300 cycles | `test_hundreds_of_cycles_grow_the_log_steadily` |
| Reconsidering A reached B and not C | The whole network that relies on A, with the path | `test_the_whole_chain_is_reached_and_history_stays` |
| A workspace could be saved without its relationships | One transaction for both | `test_killed_writers_leave_no_task_without_its_relationship` |

The regressions from the 0.1 and 0.2 reviews still pass. Six lines in them now call `Engine.realisation` instead of reading the stored record, because the stored record changed. One expects the new journal schema.

Other faults found and corrected on the way:

- A 0.2 save could drop most of a workspace that had been supplied as one line of JSON.
- An operation that failed part way left changes that the next save published. So did a save that could not be written.
- A long dependency chain exceeded Python's recursion limit.
- In Tirzah's record log: five recovery faults and one slow read, listed in [persistence.md](persistence.md).

## Suppliers

- **Tirzah 97** builds on 94. It carries the corrections and adds `reading`, `verify` and `rebuild`. Nothing in it is about tasks.
- **Tirzah 95** is not needed by Jethro. Whether to close it is a decision for Tirzah's other consumers.
- **Deborah 27** was reviewed and needed no change. Containment, dependency, reading order and control stay separate, and a stub run claims neither human work nor an outcome. It merges without conflict into Deborah's main branch as of today.

## Tests

The suite runs against the pinned suppliers. It includes injected failures before, during and after publication, killed writer processes, three programs writing at once, 400 random operations compared with a replay of the log, and a 3,000-task dependency network. Persistence is not mocked. Tirzah's own suite and Deborah's own suite pass at the pinned revisions.

## Measurements

One run of `benchmarks/run.py` on WSL2 with Python 3.12, on a generated workspace. Real workspaces will differ. The full output is `benchmarks/results-0.3.0.json`. Single-call figures are medians.

| Measured | JSON, 1,000 tasks | JSON, 3,000 tasks | Tirzah, 1,000 tasks | Tirzah, 3,000 tasks |
|---|---|---|---|---|
| Authoritative file | 3.0 MB | 8.9 MB | 11.4 MB | 34.1 MB |
| SQLite index | – | – | 25 MB | 68 MB |
| Writing the workspace, in batches of 100 tasks | 0.4 s | 1.6 s | 2.4 s | 10.3 s |
| One write | 2.0 ms | 1.8 ms | 4.4 ms | 3.7 ms |
| Opening and loading everything | 0.15 s | 0.78 s | 0.36 s | 1.5 s |
| Navigation card | 14 ms | 59 ms | 13 ms | 78 ms |
| Participant's attention view | 25 ms | 78 ms | 23 ms | 83 ms |
| Intent view | 9 ms | 46 ms | 11 ms | 41 ms |
| One task from the index | – | – | 0.14 ms | 0.14 ms |
| One task's history from the index | – | – | 0.28 ms | 0.30 ms |
| One relationship step from the index | – | – | 0.11 ms | 0.11 ms |
| Reconsidering 26 dependent tasks | 6 ms | 16 ms | 19 ms | 32 ms |
| Rebuilding the index | – | – | 1.4 s | 5.0 s |

Repeated change, over 400 reopen-and-realise cycles of one task: each cycle adds 4.3 kB to the JSON journal and 12.7 kB to the Tirzah log. The first and the last hundred cycles add the same amount per cycle, to within 0.3%.

What this shows: a single write and an index read do not slow down as the workspace grows from 1,000 to 3,000 tasks. Cards, views and loading do. Writing in bulk to Tirzah took 2.4 ms a task at 1,000 tasks and 3.4 ms at 3,000. Nothing larger than 3,000 tasks was measured, and no larger figure is claimed.

## Limits

- `Engine` holds the whole workspace in memory, and reads it all again after another program writes. Several busy writers on a large workspace would feel this.
- Neither log is compacted. The Tirzah log is about four times the size of the JSON journal, and the index about twice the log.
- A participant's identity is taken from the caller and is not authenticated.
- `jethro verify` detects an index that differs from the log. It does not detect a log that someone has edited into a different valid log.
- Retiring a relationship does not withdraw a reconsideration that already passed along it. `confirm` closes it.
- The record log needs a local file system with POSIX file locks.

## Open questions

These are in the IOMR model as OQ-001 to OQ-006. Two matter before integration:

- **OQ-005** — should projections be answered from Tirzah's index rather than from memory?
- **OQ-006** — what establishes that a caller acts only as itself?

## Next steps

1. Merge Tirzah 94 and 97, and Deborah 27, then pin the merged revisions.
2. Decide OQ-006 before Abigail and a person share a workspace.
3. Try Abigail's side of [integration.md](integration.md) against a real workspace, read-only first.
4. Settle OQ-005 with figures from real use. Consider compaction at the same time.
