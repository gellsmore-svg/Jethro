# Jethro 0.5.0

## Changed

- **References.** Jethro uses the contract the suite shares, `keturah.reference.v1`. A reference names the authority, the mind or workspace, the kind, the thing and its exact revision. The form 0.4 wrote is still read.
- **Reference changes.** The current revision follows from what the owner said about the order, and not from what arrived last. A replay, a late change or a reused delivery id cannot move it back.
- **Task identity.** `task_candidates` shows what tasks share, `establish_task` records which one is meant, and `settle_identity` resolves a doubt. Each wording of a task has a number and can be read.
- **Sufficiency.** A result that was judged for no particular intent is `uncertain` for each one.
- **Repeated evidence.** Evidence that was already weighed asks nothing in other words, unless the caller says that its meaning changed.
- **Partial answers.** An answer upstream withdraws only the ground it answers. Reliance can be narrowed to aspects and to a context.
- **Recovery.** `take_up` saves another component's changes together with how far they were read. `unapplied` and `reconcile` find and repair a gap. `changes` lets others follow Jethro.
- **Tests on GitHub.** Each push to `main` and each pull request runs every test on Python 3.11 and 3.12, with the suppliers at their locked revisions. No token is needed, because the suppliers are public. This repository stays private.

## Decisions taken with the owner

1. A result with no stated applicability must not establish sufficiency for every intent.
2. Evidence that was already weighed does not ask again because its words differ. The component that understands the words may say that it should.
3. An answer upstream resolves a downstream question only where it resolves that question's own ground.

## Shown by tests

| What | Where |
|---|---|
| both 0.4 defects, on both stores | `test_changes.py` |
| any order and repetition of five changes ends in the same revision and the same grounds | `test_changes.py` |
| partial answers on random networks agree with an independent model after every step | `test_contextual.py` |
| the same words for different ends, and one task under several wordings | `test_identity.py` |
| references to things owned by seven components, in two minds and two workspaces | `test_identity.py`, `test_changes.py` |
| a process stopped between two stores' commits, during the second and after it | `test_recovery.py` |
| a restored source, including one that grew past the old position | `test_recovery.py` |
| workspaces written by 0.3.0 and 0.4.0, on both stores | `test_migration.py` |

Abigail's side is a stand-in that keeps a real Tirzah log (`tests/fixtures/mind.py`). Abigail's own task tests, on its M3.8 branch, were also run with 0.5 in place of 0.4. [integration.md](integration.md) lists what has to change there.

## Measured

Generated workspaces, single runs on one machine. `benchmarks/results-0.5.0.json` has the rest. Nothing is slower than in 0.4 by more than runs differ.

| 3,000 tasks | JSON | Tirzah |
|---|---|---|
| open and load | 1.08 s | 1.84 s |
| take up another writer's change | 0.13 ms | 0.39 ms |
| one write | 1.8 ms | 3.7 ms |
| one card | 55 ms | 56 ms |
| one participant's attention view | 114 ms | 114 ms |

Taking up 100 changes in a memory-only workspace of 2,000 linked tasks took 2.5 s, and reconciling 100 took 4.2 s. That cost grows with the number of references and grounds.

## Limits

- Jethro cannot see that an owner used one revision identifier for two different contents, as a restored store may do.
- A change to something no task refers to is not kept by `take_up`. If a task later rests on an outdated revision of it, `unapplied` finds that.
- Aspects are names that Jethro compares. They narrow the first step only.
- `TirzahStore.affected` reads the index and ignores aspects, revisions and contexts, so it can list more tasks than are asked.
- The engine holds the whole workspace in memory.
- Jethro records how a caller was established. It does not authenticate one.

## Open questions

1. `take_up` needs its caller to know the order of revisions. For Ed and Mahalath nobody has yet said where that order is kept.
2. A person's answer that a general result suffices for an intent needs a place to be asked. The `uncertain` view lists the cases. Noah's design will decide how to show them.
