# Deborah contract

Jethro binds tasks to Deborah processes. It does not copy the process language into Jethro, and it does not treat a stubbed walk as a human commitment or as realisation of a task outcome.

Two exports are read.

## Export that carries `control`

Deborah's plan export can record, on each step:

- `control.kind` of `step`, `conditional`, `iterative`, `parallel` or `unresolved`, plus the construct, whether it was resolved, the construct lines and the parsed modifiers
- `containment`, separate from `depends_on`
- `reading_order`, which is not an execution dependency
- `dependency_basis: containment` only where a child of ordinary work still waits for its parent
- `source_step`, `definition_ref` and `step_ref`
- `content_sha256` when the caller passes the source text

Children of conditional, iterative, parallel and unresolved constructs do not gain an unconditional `depends_on`. An unresolved construct stays unresolved rather than becoming a dependency. Jethro copies containment into `part_of`, and copies `depends_on` only where the basis is containment or the edge is an ordinary dependency. `reading_order` is stored and is not turned into `depends_on`.

The interpreter still releases ready steps in synthetic id order. `s10` can run before `s2`. That order is a scheduler choice. It is not a task dependency.

`definition_ref` names the exported revision. Jethro also records a consumer SHA-256 of the source text. A changed digest rebinds a task only when the caller calls `rebind_process`.

`StubHandler` does not perform a step tagged `HUMAN` or `GATED`, and it does not invent a gated decision. Every stub result has `establishes_outcome` false and `performed_by_human` false. Jethro stores the walk as evidence. `record_realisation` remains explicit.

`BINDS` tokens are stored and not resolved.

## Older export, without `control`

An installed Deborah that does not yet export `control` still flattens nested steps into `depends_on`, and a step whose control is a nested line is still exported as construct `STEP`. Jethro then reads the AST. Children of `DECISION`, `ITERATE`, `RECURSE` and `PARALLEL` are not copied as task dependencies. The plan dictionary alone is used when there is no AST, and a construct of `DECISION`, `ITERATE`, `RECURSE` or `PARALLEL` is not copied as `depends_on` either.

The stored definition lists which of these gaps still applies, so a consumer can see whether the installed Deborah had already preserved the control structure.

A Jethro task may be realised by one named step, several named steps, a whole process, one instance id, or by no process. Two tasks may bind one definition. A dependency between tasks from different processes is an ordinary Jethro `depends_on`, not an edge copied out of either plan.
