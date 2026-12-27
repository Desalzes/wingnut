# A wide read past the last instruction

**EXP-073 · H2.10 · CYCLE_ACCURATE_RTL_SIM · INCONCLUSIVE**

The first illegal-input control stopped the experiment before any performance job ran. The comparison between two-hart conversion and the hardware packer remains unanswered. Neither a speedup nor a failure of the packer follows from this observation.

## The rejected read

The [registered protocol](PROTOCOL.md) put four illegal cases ahead of any legal job. The first ran the two-hart software converter with code `11` in the low pair of the first weight byte. The program signaled the expected error. During shutdown the wide port read beyond the last executable line. The [frozen reader](packio.py#L158) checked the address before the returned bytes. Its exclusive upper bound rejected the first address of the next line with `ValueError: code address`.

| Rising edge | Observation from the first capture |
|---:|---|
| 52618 | Narrow error tag `0xe0000003` committed. |
| 52772 | Wide read at `0x80002d00`. |
| 52793 | Wide read at `0x80002d20`. It returned the same aligned 64-byte beat. |
| 52821 | The program stored 7 to `tohost`, the encoding of exit code 3. |
| 52822 | Wide read at `0x80002d40`. The reader rejected this address. |
| 52899 | The host polled the exit. |
| 52999 | The fixed observation interval ended. |

The [linked image](firmware/elf.py) has executable bytes up to `0x80002d38` exclusive. The read-only segment runs from that address through `0x80002fe3`. All 64 bytes of the rejected beat match file offsets `[0x3d40,0x3d80)` in that segment. An independent read of the capture also found both inbound DMA retirements, the complete 16,896-byte conversion, stripe flags 3 and 0, and no tile start or output DMA. The comparison stopped as registered. There are zero verified jobs, no second launch and no continuation of this experiment.

The [pinned cache predictor](https://github.com/KULeuven-MICAS/cluster_icache/blob/d94589ebb6a9fd6b487dcf3a6534ba784b2a37ec/src/snitch_icache_l0.sv#L289-L395) can propose the next 32-byte line on a hit. It does not resolve the final indirect return during predecode. The sequence is consistent with lookahead. The shared bus alone identifies neither the requester nor any instruction execution. This control was untraced.

## Check the evidence

The [registration](https://github.com/Desalzes/wingnut/commit/5ec88980eff3ca41b9d91106f6c132b50d1534e6) precedes the [apparatus](https://github.com/Desalzes/wingnut/commit/537c0cf1a492c6c5e866f67a8c585b1c966a0fe1). Both labs passed 111 tests apiece, including the 49 structural mutations. The component suite also checked 259 native stripe inputs in both orders, 257 packer schedules, eight protocol faults, four altered traces and the existing mover and memory controls. The linked applications were byte-identical. The model links reproduced within each build.

From this directory the following commands check the [portable record](../snax-pack-report/stopped.json) and exercise its reader. The record is a compact witness with digests for the 11 path-independent files. It cannot authenticate absent raw files. The separate twelfth file contains the local ELF path.

```bash
cd ../snax-pack-report
python3 -IB check.py
python3 -IB -m unittest discover -s . -p test_check.py -v
```

Use [BUILD.md](BUILD.md) for full reproduction in a separate directory. The full check requires both the retained capture and the application. See [BACKGROUND.md](BACKGROUND.md) for the layout question and its prior art.
