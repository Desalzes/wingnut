# Reproduce the stock SNAX ALU control

Three fresh local builds each completed 100 integer additions with zero mismatches in **CYCLE_ACCURATE_RTL_SIM**. The inputs differ because upstream generates them without a seed. This checks the stock software, streamer, ALU and testbench together on the recorded inputs. It says nothing about low-bit arithmetic, throughput, energy or silicon.

The [upstream generic LLVM recipe](https://github.com/KULeuven-MICAS/snax_cluster/blob/b999090b9bb819d22ccf757f63f0383040392205/.github/workflows/ci.yml#L132-L234) builds several software targets. This guide restricts the run to the [one ALU test](https://github.com/KULeuven-MICAS/snax_cluster/blob/b999090b9bb819d22ccf757f63f0383040392205/target/snitch_cluster/sw/snax-alu-run.yaml). One manual build and two runs of the packaged commands passed. The second packaged run used the nine-entry inventory below. After tightening the trace checks, we reread the retained evidence from all three runs. Keep these checks separate from any comparison proposed in [#67](https://github.com/Desalzes/wingnut/issues/67).

## Fresh native build

Use Linux x86-64 with an executable local scratch filesystem. Provide Bash, Python 3.11 or newer, Git, curl, tar, gzip, GNU coreutils, diffutils, findutils, Make, Perl, awk, sed, grep, binutils including readelf, and standard build tools in the system path. Allow access to public GitHub sources and assets, the two pinned Conda channels and Maven Central. Review [stock.sh](tools/stock.sh) before running it. It builds and runs third-party software as your user. A private directory and clean environment do not provide a security sandbox.

Start at the Wingnut root. The kit uses only the new lab directory for generated files. Choose a short absolute path without spaces outside the repository. Use a fresh 12 GiB scratch budget. The original run used about 3.8 GiB of sampled disk space, two CPU cores of quota, a 6 GiB memory limit, no swap and no GPU. Apply local resource controls separately. The commands below use low priority and external timeouts.

```bash
set -euo pipefail
KIT="$PWD/research/snax-stream/tools"
LAB="$(realpath "$(mktemp -d)")/stock"
printf 'Keep this lab for inspection: %s\n' "$LAB"
bash -n "$KIT/stock.sh"
env -i PATH=/usr/bin:/bin nice -n 17 timeout -k 12s 30m bash "$KIT/stock.sh" prepare "$LAB"
python3 -I "$KIT/verify.py" rtl "$LAB"
python3 -IB "$KIT/smoke.py" --build-id "$LAB" | cmp - "$LAB/built.sha256"
```

The prepare step requires a nonexistent lab. It creates private home, temporary, cache and tool directories, then checks out [SNAX b999090](https://github.com/KULeuven-MICAS/snax_cluster/tree/b999090b9bb819d22ccf757f63f0383040392205) and its three exact gitlinks. It installs [Pixi 0.87.0](https://github.com/prefix-dev/pixi/releases/tag/v0.87.0) locally after checking the release archive. It uses `install --no-config --locked` and `run --no-config --frozen`. It copies the [resolved Bender lock](tools/Bender.lock) before checkout. Keep this file intact because upstream includes floating references. The upstream AXI override selects 0.39.1.

The model uses `CFG_OVERRIDE=cfg/snax_alu_cluster.hjson`, serial RTL generation, the three cluster headers, math library, rtl-generic runtime, ALU driver and application. The model target is `bin/snitch_cluster.vlt` with Make `-j2`, default flat Verilation, no VCD and no compiler cache. See `prepare.log` for the commands and `built.sha256` for the lab-specific executable and input identities.

## Run exactly once

Use the same shell and lab. This step refuses an existing run directory. It invokes the unmodified driver with `--simulator verilator sw/snax-alu-run.yaml --run-dir "$LAB/run" -j 1`. Keep the entire lab on failure. Stop on any signal, timeout, failed command or disagreement, even if the driver printed success. The inner two-minute timeout isolates the driver process group and kills it on expiry. A missing or nonzero status fails the check.

```bash
env -i PATH=/usr/bin:/bin nice -n 17 timeout -k 12s 5m bash "$KIT/stock.sh" smoke "$LAB"
cat "$LAB/run/wrapper.txt" "$LAB/run/sim.txt"
python3 -IB "$KIT/smoke.py" --build-id "$LAB" | cmp - "$LAB/built.sha256"
python3 -IB "$KIT/smoke.py" "$LAB" | cmp - "$LAB/smoke.sha256"
```

The launcher compares all four entries of `built.sha256` before and after the run, covering the model, RTL file list, generated header and ELF. The nine entries of `smoke.sha256` cover the model, ELF, header, simulator and wrapper output, two hart traces, command status and recorded ELF path. Compare complete inventories in their original order to catch missing, duplicate or partial records.

The [generator](https://github.com/KULeuven-MICAS/snax_cluster/blob/b999090b9bb819d22ccf757f63f0383040392205/target/snitch_cluster/sw/apps/snax-alu/data/datagen.py) draws unseeded inputs. Preserve `snax_cluster/target/snitch_cluster/sw/apps/snax-alu/{data/data.h,build/snax-alu.elf}`. The following SHA256 values identify the local observations. Check new builds against their own headers and linked data.

| Build | Header | ELF |
| --- | --- | --- |
| Manual | `05dc71c84c4dde90330921909ce6277392c03794e0b6bbbcdf29694cdc0f4658` | `e064c1533b621328c5beb31c032e8b9b24fb7c1b28b7a470e41696865c2fae80` |
| Packaged 1 | `d2bf5c497fcd2e2f5d82ca9d0e0dfe87b5476548b14e83931c5d636a434918fd` | `499fc0cff265242dae893fc42f2fedd1f9935c971c57e8ea113314fa9d0f5328` |
| Packaged 2 | `741eaf9cd8fd44f7c6b9e54c3f89ff153ec6a60e36578c70d46702d97e38c0dc` | `47b8b7cdf7687e5f22a162f0fbbaf45561ec4d921d92f1b707a20cde15d4d951` |

The [firmware](https://github.com/KULeuven-MICAS/snax_cluster/blob/b999090b9bb819d22ccf757f63f0383040392205/target/snitch_cluster/sw/apps/snax-alu/src/snax-alu.c) loads both arrays, waits, synchronizes, programs the accelerator and checks local outputs. The [smoke reader](tools/smoke.py) checks mode 0, 25 four-lane iterations, the 100 golden additions, one exact passing invocation and unique successful output. It rejects explicit interruption and timeout diagnostics. The ALU counter is a sanity check only.

The [linked reader](tools/linked.py) checks the three scalars and all three arrays against their ELF32 `PT_LOAD` images, including zero fill. It locates the pinned DMA setup and comparison instructions in `main`. Hart 1 must issue both 800-byte transfers from the linked arrays to the expected TCDM addresses. Hart 0 must issue 100 ordered comparisons with 400 word loads at the expected addresses. Each high and low XOR operand must match the corresponding half of the independently checked sum, with the error count staying zero. The last issued store to the ELF's `tohost` symbol must report success after those comparisons. These checks require normal host termination and the pinned instruction and trace formats. Review any compiler drift before accepting a new format. The traces show what the harts issued and compared. They do not directly record accelerator write strobes.

## Reuse the pinned inputs

[verify.py](tools/verify.py) is read-only and cumulative. Run `python3 -I "$KIT/verify.py" STAGE "$LAB"` with a stage from the table. It never fetches or executes an upstream workload. Use a pristine stock checkout for these checks. Generated artifacts and a different program need their own checks.

| Stage | Additional checks |
| --- | --- |
| `source` | Git revisions and tracked content, three submodules, SHA256 of both Pixi and Bender inputs and the cluster configuration |
| `packages` | Pixi binary and 169 installed package identities against the original lock, including URL, version, build and SHA256 metadata |
| `checkout` | Exact Bender lock and 22 resolved checkout revisions |
| `rtl` | [Spike archive](https://github.com/riscv-software-src/riscv-isa-sim/tree/98d2c29e431f3b14feefbda48c5f70c2f451acf2), [JVM file inventory](tools/jvm.sha256) and absence of unexpected cached JAR or POM files |

The recorded environment used Bender 0.28.2, Verilator 5.034, generic Clang 21.1.6, GCC 14.2.0, Python 3.12.11, JDK 23.0.2, sbt launcher 1.10.2, project sbt 1.11.3, Scala 2.13.14, Chisel 6.4.0 and llvm-firtool 1.62.0. The setup compares extracted Spike files to a separate checkout before configuration. The JVM inventory covers 437 Maven artifacts, 87 boot JARs, firtool and the private repository configuration. Those hashes check resolution after elaboration. They do not authenticate artifacts before execution. Metadata checks also cannot detect arbitrary modifications to installed package files.

Use `PIXI_NO_PROGRESS=true`. Pixi rejected the numeric boolean. The private directory descriptor in the launcher avoids sbt's Unix socket path limit while keeping temporary files under the lab. The original failed setup attempts preceded the single successful smoke invocation. Treat changes in tool identities or cache inventories as differences to investigate. Do not regenerate locks in place to pass the checks.

Warnings included math library diagnostics, multi-register generation, wide dynamic CSR indices, missing pins, an implicit signal, shortreal conversion and inferred testbench latches. Preserve full logs. This narrow result does not establish warning-free RTL or correctness for other configurations.

Run the synthetic controls without fetching dependencies from the Wingnut root.

```bash
python3 -IB -m unittest discover -s research/snax-stream/tools -p 'test_*.py' -v
```
