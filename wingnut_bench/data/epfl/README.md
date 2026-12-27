# EPFL combinational benchmarks for CAP-006

The three binary AIGER files are byte-identical to ctrl, int2float and cavlc in
[lsils/benchmarks at 82d8cc6](https://github.com/lsils/benchmarks/tree/82d8cc6910419298e713a46644ed59fd3df53038/random_control).
The upstream MIT license is included as [LICENSE.EPFL](LICENSE.EPFL).

Luca Amaru, Pierre-Emmanuel Gaillardon and Giovanni De Micheli,
“The EPFL Combinational Benchmark Suite,” IWLS, 2015.

## Reproduce the baseline

Use a trusted checkout with Python 3.11 or newer on Linux with kernel
isolation. The platform check accepts `platform.machine()` values
`x86_64` and `aarch64`. Leave `WINGNUT_UNSAFE_NO_SANDBOX` unset.
Both the fixture and the registered baseline require isolation. Once
registered, CAP-006 also makes it mandatory for `evaluate --all`.
Run from the repository root and stop if any command fails.

```sh
python3 -m wingnut_bench evaluate CAP-006 --strict
python3 -m wingnut_bench evaluate CAP-006 --root tests/fixtures/epfl --strict
python3 -m unittest discover -s tests -p test_cap006.py -v
```

The greedy fixture and permutation logic are unchanged from Wingnut commit
`5aa5b7689b7eaf90f9d3046f9fd084a3e2495f3c`. The AIGER reader from that
commit now rejects negative counts, out-of-range output literals and
truncated gate deltas. The registered baseline must
match the frozen fixture byte for byte. Submissions remain closed while the
baseline is pinned. The registration tests compare both copies at each
published offset.

The isolated worker calls `map_aig_to_lut4(num_inputs, and_gates, output_lits)`
on each graph, with five seconds total mapping time. Each result contains a
list of at most 2,000 four-input LUT tuples and a list of output wires. Primary
inputs come first, then constant zero, then LUT outputs in topological order.
The first input pin is the low bit of the mask index. The parent checks every
output on all input combinations and computes LUT count × (10 + greatest
output depth) separately for each graph.

| Graph | LUTs | Depth | Cost |
| --- | ---: | ---: | ---: |
| ctrl | 81 | 7 | 1,377 |
| int2float | 110 | 8 | 1,980 |
| cavlc | 327 | 10 | 6,540 |
| Total | | | 9,897 |

## Verify paired results

Once registration lands on main, fetch the project's main branch. If
`origin` points to your fork, replace it with the project remote.

```sh
git fetch origin main
base=$(git rev-parse --verify 'FETCH_HEAD^{commit}')
echo "$base"
```

Review that exact commit before continuing in the same shell. It must
contain the registered `capsule.json` and `submission.py` for CAP-006.
On revisions with capsule-local referees, grading code from the base can
run outside submission containment. To reproduce a CI run, use its tested
checkout and set `base` to the full PR base SHA from that run.

```sh
python3 -m wingnut_bench.holdout_gate --base-ref "${base:?}" --offsets 1 77
```

Use the command's exit status for the overall verdict. Its JSON rows report
individual measurements. Even two winning rows can accompany a nonzero exit
if the public evaluation fails. An unchanged baseline must match on each
offset. Any future change must improve the public score and each same-base
offset by at least 2% under containment, with the same source throughout.

Opening submissions requires a separate maintainer review. Neither a fixture
run nor a successful baseline replay promotes a mapper.
