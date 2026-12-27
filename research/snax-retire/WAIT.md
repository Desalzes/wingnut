# EXP-071 firmware

Use a fresh external lab for each build. Follow the [EXP-070 application
instructions](../snax-stream/sw/README.md) for prerequisites and make targets.
From the Wingnut root with the absolute lab directory in `WORK`, install the
app once and apply the wait change immediately, before any app build.

```bash
set -euo pipefail
SX="${WORK:?}/snax_cluster"
python3 -IB research/snax-stream/sw/overlay.py "$SX"
python3 -IB research/snax-retire/firmware.py install "$WORK"
```

Continue at `target="$SX/target/snitch_cluster"` in those instructions. After
the build run the following instead of the old ELF checker.

```bash
set -euo pipefail
export WN_RETIRE_ELF="${WORK:?}/snax_cluster/target/snitch_cluster/sw/apps/wingnut-stream/build/wingnut-stream.elf"
python3 -IB research/snax-retire/firmware.py verify "$WN_RETIRE_ELF"
python3 -IB -m unittest discover -s research/snax-retire -p test_firmware.py -v
```

Require all seven tests with no skips. Four need the real linked ELF. The
negative ELF controls change copies of its bytes in memory only. They do
not inject a fault into running hardware.

## What changed

The installer checks the four filenames and original C digest, then replaces
only the two calls to `snrt_dma_wait_all()`. The resulting C SHA-256 is
`fd28c5a9e1f9abc47806ce37be25cdadd92f14201bfd5509a5d724d43af3e7d0`.
Both modes use this one program. The inline assembly clobbers `t0`, `t1`
and memory. It sets `t1` once, reads the channel-zero completed ID into
`t0` with DMSTATI selector zero (word `080002ab`), then branches back to
the read on inequality. Equality leads to the original fence and barrier.

| Phase | Expected ID | Set t1 | Poll | bne | Fence | Barrier |
| --- | ---: | --- | --- | --- | --- | --- |
| Inbound | 3 | 800003e8 | 800003ec | 800003f0 | 800003f4 | 800003f8 |
| Outbound | 4 | 8000060c | 80000610 | 80000614 | 80000618 | 8000061c |

PCs are hexadecimal. These IDs rely on [the reset state and three
commands](PROTOCOL.md) for one job. All waiting is charged to the original
job interval.

## Static evidence

`firmware.verify(elf: Path)` checks the reviewed RV32 layout, instruction
sites, dependent branch operands and targets, and 18 named symbols. It
hashes each of the three PT_LOAD headers followed by its bytes in order,
requiring `77bebd85822186d25616452299b94035b1e6bd16c3623ac3396ad2c413ea4693`.
The returned JSON includes absolute PCs, symbol address and size pairs,
and a separate full ELF digest. Require full ELF identity within a build
and preserve the digest separately for each build. The load digest excludes
nonloaded metadata. The checker reuses the pinned EXP-070 reservation
calculation and unchanged instruction words, with the new offsets.

Static inspection cannot show that either poll received a matching reply
or that transfers retired before the tag. Check execution, both harts,
handshakes and the unchanged endpoint independently under the
[protocol](PROTOCOL.md).
