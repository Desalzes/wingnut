# Mathematical Research Backlog

These are **proposed questions**, not novel theorems, verified improvements or scored challenges. Start with a precise model and public prior-art review. Use the [problem template](PROBLEM_TEMPLATE.md) when adopting one; pure questions can be added without an engineering bridge.

| ID | Priority | Question | First tractable objective | Bridge | Status |
|---|---|---|---|---|---|
| MATH-001 | High | How do bilinear rank, addition count and bounded intermediate width trade off for small polynomial products? | For small degrees and fixed integer inputs, specify a weighted cost model, compare direct and factored decompositions, and search for rigorous bounds without assuming they transfer across fields. | CAP-001 | OPEN |
| MATH-002 | High | What bounds are attainable for size/depth of multi-output Boolean circuits using LUT4 gates? | Enumerate exact small instances with shared subexpressions, establish a simple lower bound under an explicit gate/fan-out model, and distinguish it from a heuristic upper bound. | CAP-003 | OPEN |
| MATH-003 | High | How much prefetch can imperfect lookahead save under finite memory and a transfer budget? | State a toy two-tier caching model, derive a bound or counterexample under specified prediction error, and compare to an offline oracle. | CAP-002 | OPEN |
| MATH-004 | High | When do low-bit, multiplication-free operators preserve the numerical behavior of a chosen linear map or learning update? | Derive an error bound for one precisely defined quantized operator; test adversarial inputs and identify the cost of added lookup and aggregation operations. | Track 2 | OPEN |
| MATH-005 | Medium | How do repeated model updates amplify or contract approximation errors in an iterative self-improvement loop? | Formalize a toy update map, state conditions for stability or divergence, and seek proof and counterexamples; avoid claims about general intelligence. | Mathematical AI | OPEN |
| MATH-006 | Open | Independent pure mathematics or proof review | Select a public theorem/conjecture or original question, write the exact statement and dependencies, and pursue a limited claim, counterexample or formalization. | None required | OPEN |

A contributor may choose a different problem. Register a specific question and why it is tractable (including existing work and assumptions). Update status based on evidence, not effort or optimistic projections. Keep unsuccessful investigations accessible.
