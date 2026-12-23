<!-- Capsule PRs: change only capsules/CAP-xxx/submission.py. See docs/worked-example-capsule-pr.md. Delete sections that do not apply. -->

**What and why.** One or two sentences: the change and the idea behind it. Link the issue if there is one.

**Scores** (capsule PRs: from `python3 -m wingnut_bench evaluate CAP-xxx` and `python3 -m wingnut_bench.holdout_gate --base-ref origin/main --offsets 1 77`)

| Offset | main | this PR | gain |
|---|---|---|---|
| 0 (public) | | | |
| 1 | | | |
| 77 | | | |

**Evidence tier.** For example `SOFTWARE_TRACE_SIM`, `SYNTHESIS_PNR_ESTIMATE`. See CONTRIBUTING.md.

**Dead ends.** What you tried that did not work.

**AI assistance.** Which parts were AI-assisted, and how you checked them.

- [ ] `python3 -m unittest discover -s tests` passes locally
