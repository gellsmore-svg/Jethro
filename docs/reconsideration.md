# Reconsideration across components

A changed understanding, decision or requirement can make work worth looking at again. Each component keeps the part it can judge.

| Part | Who supplies it |
|---|---|
| What was written since a revision | Tirzah, `changes` |
| What relies on it, over several steps, with the path | Tirzah, `reach` |
| Which requirements a changed requirement affects | SCL, `analyse_impact` |
| Whether a belief or decision really changed | the component that owns it |
| Which tasks rest on it, in which context, and whether their results still suffice | Jethro |

Tirzah follows the predicates it is given. It does not know what they mean, and it creates no reconsideration.

A thing in another component is named `owner:kind:identifier@revision`, for example `abigail:question:agenda:cbo:17@3`. The identifier may contain colons. `Engine.rest_on` relates a task to it, and `Engine.reference_changed` reports a later revision. Jethro keeps the name and no copy.

`examples/changed_understanding.py` shows this with one task chain and two intents. `tests/test_references.py` joins SCL's impact analysis and Tirzah's `changes` and `reach` to Jethro.
