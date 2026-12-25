# Jethro 0.4.0

## Changed

- Distinct evidence is kept when its wording repeats. An exact repeat changes nothing.
- A result for one intent no longer settles a question asked for another. `holds_everywhere_because` states a global result.
- Results, sufficiency, executions and pertinence are separate records. Executions can cooperate and share a result.
- The host can bind the caller. Projection shows overlapping aspects, each intent's reasons, and unscored factors.
- Tasks can rest on things other components own. `jethro.call` offers the contract (`jethro.public.v3`) as JSON.

Both defects were reproduced on 0.3.0, on both stores, before they were corrected. The files 0.3.0 wrote are migration fixtures.

## Measured

Generated workspaces, single runs on one machine. `benchmarks/results-0.4.0.json` has the rest.

| 3,000 tasks | JSON | Tirzah |
|---|---|---|
| open and load | 1.05 s | 1.75 s |
| take up another writer's change | 0.11 ms | 0.39 ms (51 ms before Tirzah indexed revisions) |
| one write | 1.8 ms | 4.5 ms |
| one card | 55 ms | 71 ms |
| one participant's attention view | 115 ms (78 ms in 0.3) | 119 ms (83 ms in 0.3) |

## Limits

- The engine holds the whole workspace in memory. Opening, cards and projections grow with its size.
- Each reconsideration scans earlier grounds: about 0.6 ms more CPU for each 100 cycles, with Tirzah.
- Jethro records how a caller was established. It does not authenticate one.
- Evidence that 0.3 dropped cannot be recovered. See [persistence.md](persistence.md).
- The product IOMR proposal still describes 0.3. It has not been updated for 0.4.

## Questions for Graham

1. A result recorded with no context answers every context where no more specific question is open. Should it answer only the general one?
2. When evidence arrives in new words but was already weighed, Jethro asks again. Is that right?
3. When a question is settled for one intent, should tasks that relied on it for that intent be settled too, as they are now?
