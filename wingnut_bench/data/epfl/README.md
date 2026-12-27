# EPFL combinational benchmarks for CAP-006

The three binary AIGER files are byte-identical to ctrl, int2float and cavlc in
[lsils/benchmarks at 82d8cc6](https://github.com/lsils/benchmarks/tree/82d8cc6910419298e713a46644ed59fd3df53038/random_control).
The upstream MIT license is included as [LICENSE.EPFL](LICENSE.EPFL).

Luca Amaru, Pierre-Emmanuel Gaillardon and Giovanni De Micheli,
“The EPFL Combinational Benchmark Suite,” IWLS, 2015.

## Reproduce the baseline

From the repository root on a supported Linux host, run

```sh
python3 -m wingnut_bench evaluate CAP-006 --root tests/fixtures/epfl --strict
python3 -m unittest discover -s tests -p test_cap006.py -v
```

The greedy fixture, AIGER reader and permutation logic are from Wingnut commit
`5aa5b7689b7eaf90f9d3046f9fd084a3e2495f3c`. The baseline is a test fixture.
It has no leaderboard entry and submissions are closed pending registration.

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

Activation requires a separate maintainer review and mandatory same-base
comparisons on both published offsets. A fixture run cannot promote a mapper.
