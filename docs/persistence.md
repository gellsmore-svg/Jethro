# Persistence

Jethro has two stores. They hold the same workspace and behave the same through `Engine`.

| | `JsonStore` | `TirzahStore` |
|---|---|---|
| Needs | nothing further | the Tirzah revision in `suppliers.lock.json` |
| Authoritative file | one append-only journal | Tirzah's append-only `records.jsonl` |
| Index | none; the journal is read into memory | derived `index.sqlite`, rebuilt from the log |
| Earlier states | events only | any earlier workspace revision |
| Read one record without the workspace | no | yes |

Use `JsonStore` for one person or a small tool. Use `TirzahStore` where several programs share tasks, where earlier states matter, or where other Digital Mind components should follow the relationships.

## Why Tirzah's record log

Three choices were open.

- **Tirzah's experimental snapshot store**, which 0.2 used. It rewrites one JSON document and limits each source to 64 KiB. Pull request 95 raises the document limit from 1 to 32 MiB. A larger limit is still a limit, and every save still rewrites the document. Jethro no longer needs that pull request. It stays open for any other consumer.
- **A database inside Jethro.** This would repeat what Tirzah supplies.
- **Tirzah's ledger and record log**, from pull request 94. Readable records are authoritative, and SQLite is only an index. Entities, assertions, supersession and transactions are generic, so no Jethro meaning enters Tirzah.

The third was chosen. Testing found faults in the record log, and they are corrected in Tirzah pull request 97 as generic behaviour:

- A process that already had the log open could miss a commit whose writer had stopped, or keep using an index that another process had replaced. Its next write then went missing from the index.
- After a half-written line, the next write made the log unreadable.
- A write that failed part way was reported as a success.
- Following a relationship backwards read the whole instance.
- There was no way to read several things from one state, to check the index against the log, or to rebuild it on request.

Tirzah's document memory and its experimental JSON and MongoDB modes are unchanged.

## How a workspace is held in Tirzah

The mapping is in `jethro/tirzah_store.py`. Tirzah does not know it.

- Every record is an entity named `{collection}:{record id}`. A task and its realisation cannot share an identity. In 0.2 they did, and one replaced the other.
- Events, results, runs and archives never change, so the entity holds the record. Tirzah refuses a different body for the same entity. Jethro refuses to remove one, or to edit the event history.
- Every other record's state is a `record_state` assertion. A change supersedes it, and the earlier state stays.
- A relationship is also an assertion between the two entities, named by its kind. `proposed_for` is recorded as `proposed`, and other relationships as `accepted`. Retiring a relationship retracts the assertion and keeps the record.
- Everything whose outcome relies on something else also has a `relies_on` assertion to it, whatever kind of relationship says so. Tirzah's `reach` can then follow reliance without knowing Jethro's rules. `TirzahStore.affected` does that. A test compares it with the engine on random networks.
- References such as `realisation_of`, `executed_by` and `concerns` are assertions too, so one task's history can be read without loading the workspace.

## Transactions

One operation, or one `Engine.batch`, is one Tirzah transaction and one line in the log. The records, their relationships and the workspace revision are published together or not at all.

- **Conflict.** The revision is checked inside the transaction. A save based on an older revision raises `store.conflict` and changes nothing. Read again and repeat the operation.
- **Failure before the line is complete.** The log is cut back, the index is rolled back, the workspace in memory is put back, and the error is raised.
- **Failure after the line is complete.** The change is published. The index is rebuilt from the log, and the call succeeds.
- **A process that stops.** The next reader or writer cuts off an unfinished line, or takes up a finished one, before it does anything else.
- **Reading.** A reader holds a shared lock, so it sees one published state.

`jethro verify` replays the log and compares it with the index. Deleting `index.sqlite` loses nothing. To move or back up a workspace, copy `records.jsonl`.

`JsonStore` gives the same guarantees to operations, batches and conflicts. Its journal is schema `jethro.journal.v2`.

## Bounded reads

`TirzahStore` reads these from the index: `record`, `revisions`, `related`, `affected`, `task_history` and `load_at`. All but the last work without loading the workspace. `revisions`, `related` and `task_history` take `limit` and `offset`.

`Engine` works on a workspace in memory. It reads the whole workspace when it opens. After another program writes, it reads only what that program wrote. The [report](report-0.5.md) has the measured cost.

## Moving from 0.4

Open the workspace with 0.5. It is read and saved as described for 0.3 below, and 0.4 refuses it afterwards. No event, result or ground is altered.

- **A result judged sufficient in general** no longer answers for each intent. `jethro migrate` lists those tasks and intents under `sufficiency_uncertain`, and the `uncertain` view shows them. Call `record_sufficiency` or `confirm` with `intents` or `holds_everywhere_because` where the result suffices.
- **References** are written in the shared form. The old form, `owner:kind:identifier@revision`, is still read. It could not name a mind or workspace, so `state_instance` completes the references of one authority, once somebody says which one was meant.
- **Revisions.** 0.4 could take a replayed notice as current. Every revision it saw is kept, and none is presented as certainly current until `state_history`, `follows` or `counted` gives the order.
- **Repeated evidence.** A ground that 0.4 opened because the same evidence came in other words stays open as it was.

## Moving from 0.3

Open the workspace with 0.4. Both stores are read as they are, and the first save writes the new form. A journal is kept beside the new one with `.bak` added, or `.bak2` if that name is taken. A record log needs no copy, because its earlier states stay readable. Jethro 0.3 refuses a workspace that 0.4 has written.

- The reason and evidence of each notice become a ground. No event is altered.
- 0.3 dropped evidence that arrived in words already used. It cannot be recovered from the workspace. It can be given again.
- 0.3 let any new result close the questions of every intent. Those notices stay closed, because the result may have been enough. `jethro migrate` lists them under `settled_elsewhere`, and `reconsider` asks again where one was not.
- Code that calls `record_realisation` or `confirm` without a context now settles only questions asked in general.
- A notice in `store.load()` no longer has `because` and `evidence`. The notices that `reconsider`, a card and an explanation return still have both.

## Moving from 0.1 or 0.2

A JSON workspace needs no command. Jethro reads it, and the first save writes a complete new journal and keeps the old file beside it with `.bak` added. Jethro 0.2 refuses a 0.3 journal.

To move any workspace into a record log, or back out of one:

```bash
jethro migrate old-workspace.json new-log --tirzah
jethro migrate new-log exported.json
```

The source is not changed. The destination must be empty, and it is read back and compared before the command reports success. An event records where the workspace came from.

The same command reads a 0.2 Tirzah snapshot. In 0.2 the first realisation recorded through Tirzah replaced the task's own record, and the workspace could then not be loaded. The replaced record is still in the snapshot as an earlier revision. The import takes it from there and lists it under `recovered`. A snapshot over 1 MiB can only be opened by the Tirzah revision of pull request 95, so put that revision on the path for this one step and import to JSON. A 0.1 snapshot, which held the workspace as one source, is refused.

What changes in the workspace:

- Realisations and executions no longer contain their history. The original record is kept, unchanged, in `archives`, and `Engine.realisation` returns the whole history and evidence.
- Code that read `store.load()["realisations"][task]["evidence_ids"]` or `["history"]` should use `Engine.realisation(task)`.
- When a task is reopened, its dependents' recorded standing no longer changes. Use `Engine.realisation(task)["status"]`, a card or a projection, which compute the standing for a context.
- Events written before the move are not altered.

Jethro 0.2 refused files written by 0.1. Jethro 0.3 reads them.

**If you gave Jethro 0.2 a workspace as one line of JSON**, for example an exported `store.load()`, check that file. The first 0.2 save kept only the records that changed in that save, and without a final newline the file was read as empty. Files that Jethro itself wrote are not affected. Jethro 0.3 corrects both faults. It cannot recover what 0.2 already dropped.

Nothing in either store runs on a timer.
