# How Wingnut could sustain open research

**Proposal for a first pilot.** Wingnut currently runs free public challenges. This proposal sets out what to test before offering paid work or promising rewards.

## Who would pay, and why?

Start with teams building local AI software for consumer GPUs. When a model outgrows video memory, a team has to decide whether to spend engineering time on smarter data movement or require a bigger GPU. A public, reproducible comparison could help them make that decision.

The proposed business is **sponsored engineering research**. A partner pays for the work of turning a real bottleneck into a fair test and checking the best ideas on hardware. Anyone can use the published test and results under the project's [licenses](../LICENSING.md). The partner gets a study designed around its decision and a technical walkthrough with the people who ran it.

| Participant | Brings | Receives |
| --- | --- | --- |
| Software team or hardware vendor | A specific decision, a shareable workload, funding or loaned equipment | A comparison on agreed hardware, limitations and a recommendation |
| Independent contributor | A design, an implementation or an attempt to reproduce a result | Fast feedback, public credit and a reusable example of their work |
| Wingnut maintainers | Benchmark design, review, measurement and publication | Funding for engineering time and a test the next project can reuse |
| Public | Independent scrutiny and new use cases | Code, methods and published results, including unsuccessful approaches |

## First pilot · Local AI on a 16 GB GPU

**Decision** — Is it worth integrating a new memory scheduler into a local inference engine?

1. **Agree on a test.** Identify a shareable mixture-of-experts model, inference engine, workload, hardware configuration and existing scheduler. Agree on a useful improvement threshold and acceptable output quality before testing.
2. **Screen ideas cheaply.** Use [CAP-002](../capsules/CAP-002) to compare policies in simulation. Document any gaps between the simulator and the target machine.
3. **Check the result on hardware.** Compare the baseline and candidate under the same conditions. Report time to first token, sustained tokens per second, peak memory use and variation across repeated runs. Separate cold and warm starts.
4. **Publish the decision.** Release the test scripts, configuration, measurements and limitations. Explain whether the team should integrate the change, run a narrower test or stop.

The existing 34.7% reduction from the original baseline in the simulated score motivates this pilot. The physical result is still an open question.

## How to fund it

| Proposed support | What it covers | When to pursue it |
| --- | --- | --- |
| Equipment loans or compute credits | Access to a second machine for replication | When hardware access limits a specific test |
| Fixed-scope sponsored study | Engineering, benchmark design, review, hardware runs and a findings report | Once a partner agrees on a decision and publication terms |
| Grants | Shared tools, documentation and independent reproduction | When several challenges need the same infrastructure |

Build a quote from estimated engineering and review hours at agreed rates, equipment and compute costs, and a maintenance allowance. Track actual costs, including maintainer time. Count loaned hardware separately from cash revenue. A viable pilot covers delivery and leaves enough to maintain the public benchmark.

**Independence** — Sponsors can help define the question. Publish scoring rules before submissions, disclose support and retain the right to publish negative results. Payment covers the study regardless of which design wins. Keep participation free and rankings independent of funding.

## What would justify expanding?

Before adding more research divisions, look for three signals.

- **Demand** — A team commits resources to a specific public test and uses the findings in an engineering decision.
- **Credibility** — Someone outside the original team can reproduce the comparison and explain any differences.
- **Sustainability** — The pilot covers its costs and a second team can reuse the benchmark with less setup work.

If teams want the results but cannot share workloads, test whether a public synthetic workload predicts their real behavior before scaling the program.
