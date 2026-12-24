# Deborah contract gaps

Inspected against Deborah 0.28.0, SPEC v0.15, cairn_core conformance 1.7, in the local checkout. Jethro does not modify Deborah. The adapter records the same gaps on every stored definition.

1. `document_to_plan` puts every nested step into `depends_on`, including children of `DECISION`, `ITERATE`, `RECURSE` and `PARALLEL`. Those edges are not task dependencies. Jethro drops them when the AST, or a plan step whose construct is one of those four, says so.
2. The exported `construct` of a step that carries a `DECISION`, `ITERATE` or `PARALLEL` line is `STEP`. The plan dictionary alone loses the control construct. Jethro reads `construct` and `construct_lines` on the AST.
3. Sibling steps have no `depends_on`. Reading order is not a structural dependency. Synthetic ids sort lexicographically, so `s10` is ready before `s2`. The shape-specification walk runs `record` before `decide-shape`.
4. Plan step ids are synthetic (`s1`, `s2`). A name in angle brackets is the stable handle, and it is optional. `BINDS` tokens are stored and not resolved. Jethro does not ask Deborah to resolve them.
5. A PROCESS export uses revision 1. A PLAN envelope carries an integer revision. Neither is a content digest. Jethro records a consumer SHA-256 of the source text and does not treat it as a Deborah field. A revision change rebinds a task only when the caller calls `rebind_process`.
6. `interpret_plan` walks every ready step. A completed or open walk is execution evidence, not realisation of the task outcome.
7. `StubHandler` withholds a verdict only when the exported construct is `DECISION` or `cognition` is `decide`. A PROCESS step tagged `HUMAN` or `GATED` is exported as construct `STEP`, with the tag folded into the action string. The stub then reports that step completed, including both arms of a decision and the body of a loop. Jethro does not read that completion as a human commitment or an outcome.

## Smallest extensions worth making in Deborah

These are recommendations. They are not implemented here.

1. Plan export should keep conditional, iterative and parallel structure instead of writing an unconditional `depends_on` for every child. An optional control object on the step would do it. Do not change interpreter semantics in the same change.
2. Add the source step number (`1.`, `2.1.`) as its own field. Do not replace synthetic ids. Callers already key on `s1`.
3. Add an optional definition id or content digest. PROCESS revision 1 and the PLAN integer are not that id.
4. Leave `BINDS` unresolved. Leave interpreter completion as execution evidence. Do not treat sibling reading order as a dependency.

A Jethro task may be realised by one named step, several named steps, a whole process, one instance id, or by no process. Two tasks may bind one definition. A dependency between tasks from different processes is an ordinary Jethro `depends_on`, not an edge copied out of either plan.
