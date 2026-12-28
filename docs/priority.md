# What goes before what

Priority is a comparison between tasks in a context. It is not a property of a task, and Jethro keeps no score for it.

```python
engine.prefer("task-a", "task-b", because="The chapter opens with it.", intent="intent-book",
              reasons=[{"tier": "foundational", "weighs": "dependency", "because": "Three accounts rest on it."}],
              evidence=["abigail:mind-1/memory/u-1@2"], holds_until=None)
engine.order(intent="intent-book")
```

`prefer` records one judgement: the first goes before the second, here, for these reasons. A new judgement of the same two in
the same context replaces the earlier one, which stays in the history. No other judgement is touched.

**Tiers.** A reason stands under `foundational` (other work rests on it), `domain` (it matters within a field), `intentional`
(somebody means to achieve something by it) or `situational` (because of how things are just now). They are kept apart, and
none always wins. Whoever judges says which weighed more.

**What is weighed.** `dissonance`, `value`, `dependency`, `consequence`, `commitment`, `timeliness`, `readiness`, `repetition`,
`recency` or `capacity`. The last four can be told, and by themselves they are refused: that something is new, often said,
ready or affordable does not make it matter more.

**The order.** `order` puts the open, pertinent tasks into groups, from these judgements and from what waits for what. What a
task waits for comes before it, and so takes its place in the order. Tasks in one group are not told apart. They are listed by how long they
have waited, which is a convenience and not a judgement.

It also says what a list would hide:

| Field | What it holds |
| --- | --- |
| `contradictions` | judgements that go round in a circle. They share a group, and nothing is settled for them |
| `lapsed` | judgements whose `holds_until` has passed. They no longer count |
| `look_again` | judgements that cite something revised since. They still count. Only these need judging again |
| `overlooked` | tasks that three or more others were taken up ahead of since they became pertinent |

Being overlooked does not move a task. It shows that putting it off has become a habit, so that somebody decides.

A judgement is a relationship of kind `goes_before`. The workspace format is unchanged, and an earlier Jethro shows it as
one more relationship.
