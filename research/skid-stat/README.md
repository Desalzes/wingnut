# Reading the CAP-005 reference counts

Two runs of the unchanged width-8 FIFO in [PR #24](https://github.com/Desalzes/wingnut/pull/24) produced **119** for the area formula and **32** for the mux proxy on 27 December 2026. This reproduces the discrepancy in [issue #19](https://github.com/Desalzes/wingnut/issues/19) on one pinned stack. The evidence tier is `SYNTHESIS_PNR_ESTIMATE`, synthesis only.

| Final local count or formula | Run 1 | Run 2 | Historical values reported in #19 |
|---|---:|---:|---:|
| LUT4 | 57 | 57 | 64 |
| TRELLIS_FF | 31 | 31 | 31 |
| PFUMX | 22 | 22 | 26 |
| L6MUX21 | 10 | 10 | 14 |
| LUT4 + 2 × TRELLIS_FF | 119 | 119 | 126 |
| PFUMX + L6MUX21 | 32 | 32 | 40 |

## Which reference changed?

The historical [#18 source](https://github.com/Desalzes/wingnut/blob/77c468600f9c95fdc83436d062e0bcab670d4b7c/formal_capsules/CAP-005/submission_amaranth.py) and the [#24 source](https://github.com/Desalzes/wingnut/blob/4451f462a8b95119cbade0462b4824ee7700cae5/formal_capsules/CAP-005/submission_amaranth.py) differ on lines 6 and 7 of the module docstring. The 2,856 bytes after the closing docstring are identical. The difference in reported counts therefore cannot be attributed to an edit of this controller's logic between those two commits. The surrounding runner and choice of tools can differ.

To inspect the two Git objects without executing them, run the following from a Wingnut clone. The fetch makes the PR commits available locally and leaves branches and the checkout unchanged.

```sh
git fetch --no-tags --no-write-fetch-head origin refs/pull/18/head refs/pull/24/head
git diff 77c468600f9c95fdc83436d062e0bcab670d4b7c 4451f462a8b95119cbade0462b4824ee7700cae5 \
  -- formal_capsules/CAP-005/submission_amaranth.py
```

For a future gate, pin a native toolchain and reproduce the exact stock cell inventory first. A missing final table or a baseline that appears to improve on itself should block comparisons. The stock equality check applies only to the reference. A new design needs separate functional verification and scoring.

## Check the saved observations

From the repository root, use Python 3.11 or newer. Both commands run offline with the standard library.

```sh
python3 research/skid-stat/skid_stat.py
python3 -m unittest discover -s research/skid-stat -v
```

The checker reads [run 1](fixtures/run1.txt) and [run 2](fixtures/run2.txt) by default. Pass one or more saved native stdout files as positional arguments to check those instead. It validates the final step-3 table and footer version only. It cannot establish the command, earlier diagnostics, process exit status, source identity or independence of the runs. It prints a JSON array in input order only if every inventory matches the reference.

In both raw logs the first `TRELLIS_FF` match occurs among cells skipped by AIGMAP. It happens to agree with the final count. The [draft reader](https://github.com/Desalzes/wingnut/blob/4451f462a8b95119cbade0462b4824ee7700cae5/wingnut_formal/rtl_lib/credit_skid_buffer.py#L489-L503) searches all stdout. This check uses only the final local cell table, verifies its total of 120, and requires all four exact counts. Tests include contradictory intermediate counts, a missing final section, a zero count, an unknown cell and a changed mux split with the same proxy.

## Origin and limits

- The [reference source](https://github.com/Desalzes/wingnut/blob/4451f462a8b95119cbade0462b4824ee7700cae5/formal_capsules/CAP-005/submission_amaranth.py) had SHA-256 `acbf26e51ec99972aadac68532b4c3ea3ac1c14af643ebea0364d0536ca60239`. Both runs used Python 3.11.16 and Amaranth 0.5.10 with the [original port order](https://github.com/Desalzes/wingnut/blob/4451f462a8b95119cbade0462b4824ee7700cae5/wingnut_formal/rtl_lib/credit_skid_buffer.py#L390-L396).
- The Linux x64 OSS CAD Suite 2026-12-16 archive had SHA-256 `52d40f6797973d3a07b9f3575e3298188a917503537171ba45fbaa7349e757dc`. Native Yosys 0.72+19 (`d7ebcc3a7`) used bundled ABC 1.01. Separate output directories produced identical cleaned Verilog with SHA-256 `2a5b8879b80d7c301b49110bf7ccdf4fa4fa9c784b775c547cab5a3e5e660c12`.
- The two Yosys command strings were `read_rtlil dut.il; chformal -remove; write_verilog -noattr dut_clean.v` and `read_verilog dut_clean.v; synth_ecp5 -top credit_skid_buffer; stat`. Both runs logged an ABC combinational network warning and zero problems in the final Yosys check.
- The fixtures retain stdout lines 1354 through 1374 with trailing spaces removed. Their headers and footers identify the expected format. Text alone cannot authenticate a build or prove independent execution.

This check does not execute a submission or rerun synthesis. The observations establish neither protocol correctness nor portability across tool versions. They leave the origin of 126 and 40 unresolved and make no change to any benchmark, champion or acceptance rule.
