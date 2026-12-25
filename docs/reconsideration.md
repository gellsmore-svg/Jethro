# Reconsideration across components

A changed understanding, decision or requirement can make work worth looking at again. Each component keeps the part it can judge.

| Part | Who supplies it |
|---|---|
| What was written since a position, and whether that position still exists | Tirzah, `changes`, `position` |
| What relies on it, over several steps, with the path | Tirzah, `reach` |
| Which requirements a changed requirement affects | SCL, `analyse_impact` |
| Whether a belief or decision really changed, what it means, and which revision came later | the component that owns it |
| Which tasks rest on it, in which context, and whether their results still suffice | Jethro |

Tirzah follows the predicates it is given. It does not know what they mean, and it creates no reconsideration.

## What is kept apart

| Fact | Where |
|---|---|
| the revision a task relied on | `revision` on its `rests_on` link |
| every revision reported, with who, why and when | `look_up(reference)["revisions"]`, which never change |
| what its owner said about their order | `order` on those records |
| the revision that is current, as far as that order shows | `current`, with `order_known` and `could_be` |
| one notification | its `delivery_id` |
| whether a task's result still suffices | a notice, its grounds and its answers |

The current revision is worked out from everything stated so far. It therefore does not depend on the order of arrival, and a repeat cannot move it back. Only the owner can go back to an earlier revision, through `reconcile`.

## Which tasks are asked

`rest_on(aspects=..., intent=...)` narrows what a task relies on, and for what. A change that names other aspects passes it by. A change that names none may concern any part, so it is asked. Beyond the first task the aspects say nothing, because Jethro does not know which part of that task's result the change reached.

A task that already relies on the revision reported, or on a later one, is not asked.

`examples/changed_understanding.py` shows this with one task chain and two intents. `tests/test_references.py` joins SCL's impact analysis and Tirzah's `changes` and `reach` to Jethro. [integration.md](integration.md) says how a component delivers changes and recovers.
