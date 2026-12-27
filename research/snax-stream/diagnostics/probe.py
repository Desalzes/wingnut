"""Cross-check the two diagnostic captures of the one rejected demand job."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
import resource
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import identity
import measure
import readout
from diagnostics import dma, failure, instrument, instructions, visibility
from external.trace import require
from rtl import elaboration as rtl
from sw import verify_elf

AFTER = "6a3e0a503e3b35b63176e8e3eedd944266f03bab7da230ee89537eeeed887441"


def observed_design(work):
    """Require the original design plus exactly one approved harness change."""
    sx = work / "snax_cluster"
    require(identity.digest(work / "overlay.json") == identity.OVERLAY_SHA, "original overlay")
    observer = dict(before=instrument.PRISTINE, monitor=instrument.MONITOR, after=AFTER)
    measure.receipt(work / "observer.json", observer, False)
    require(identity.digest(HERE / "dma.svh") == instrument.MONITOR, "observer source")
    pins = identity.PREPARED | json.loads((work / "overlay.json").read_bytes())
    for path, digest in (pins | {rtl.HARNESS: AFTER}).items():
        require(identity.digest(sx / path) == digest, "changed diagnostic input " + path)
    inputs = {key: rtl.read(sx, key) for key in (*rtl.PINS, *rtl.POST)}
    raw = {key: rtl.normalize(key, inputs[key]) for key in rtl.PINS}
    for name, digest in (rtl.PINS | {rtl.HARNESS: AFTER}).items():
        require(sha256(raw[name]).hexdigest() == digest, "changed RTL " + name)
    return rtl.postbuild(raw, inputs)


def observer_freeze(work, elf):
    sx = work / "snax_cluster"
    model, program = sx / identity.MODEL, sx / identity.ELF
    verify_elf.verify(program, elf)
    observed_design(work)
    return dict(model=identity.digest(model), elf=identity.digest(program), observer=AFTER,
                argv=[str(model), str(program), "--disable-tracing", "+wn_gap=16"])


def parity(capture, original, program):
    files = measure.raw_files(original, False, False)
    del files["logs/.rtlbinary"]
    require({p.name for p in capture.iterdir()} == {f.split("/")[0] for f in files},
            "unexpected capture inventory")
    logs = capture / "logs"
    require({p.name for p in logs.iterdir()} == readout.LOGS | {"wn_dma.trace"}, "observer logs")
    require((logs / ".rtlbinary").read_bytes() == f"{program}\n".encode(), "observer ELF")
    for name, digest in files.items():
        new = capture / name
        require(new.stat().st_nlink == 1 and not new.samefile(original / name)
                and identity.digest(new) == digest, "changed observation " + name)
    return failure.digest(files)


def join(issue, ack, witness):
    out = ack["outbound"]
    require(ack["mode"] == 0 and ack["early_tag"] and ack["post_tag_writes"] == 6
            and not ack["retired_before_tag"] and len(ack["problems"]) == 1, "expected early tag")
    for phase in (ack["inbound"], out):
        require((phase["selector"], phase["value"]) == (2, 0) and not phase["completed_observed"]
                and phase["last_poll_return"] < phase["retirement"], "expected busy-only polls")
    require(ack["busy_falls"] == [ack["last_w"]+1] and issue["last_poll_issue"] == ack["last_w"]
            < ack["busy_falls"][0] < out["last_poll_return"] < issue["last_poll_return"]
            < issue["barrier"][1] < issue["tag_issue"] < issue["tag_commit"] == ack["tag"]
            == witness["tag_edge"] < witness["first_pending_request"] < ack["last_commit"]
            == witness["late_commit_edges"][-1] < ack["last_b"] == out["retirement"]
            < issue["tohost_issue"], "inconsistent clocks")


def check(work, batch, observer, trace, ack, *, capture=False):
    frozen = json.loads((batch / "frozen.json").read_bytes())
    require(identity.hardware(work) == frozen["hardware"], "changed original build")
    model, elf = measure.batch_files(work / "snax_cluster", frozen)
    original = batch / failure.LABEL
    witness = visibility.check(original)
    manifest = observer_freeze(observer, elf)
    require(manifest["model"] != frozen["hardware"]["model_sha256"], "missing observer")
    if capture:
        require(not trace.exists() and not ack.exists(), "use fresh capture paths")
        ack.mkdir()
        measure.receipt(ack / "freeze.json", manifest, True)
        measure.start(trace, 0, False, [str(model), str(elf), "+wn_gap=16"])
        measure.start(ack / "capture", 0, False, manifest["argv"])
    measure.receipt(ack / "freeze.json", observer_freeze(observer, elf), False)
    issue = instructions.check(trace, original, elf)
    issue["parity_sha256"].pop("logs/.rtlbinary")  # checked locally, path depends on checkout
    observed = parity(ack / "capture", original, manifest["argv"][1])
    require(observed == failure.inventory(batch, failure.shape(batch))[failure.LABEL],
            "expected original observations")
    result = dma.check(ack / "capture")
    join(issue, result, witness)
    return dict(observations=observed, issue=issue, dma=result, observer_sha256=AFTER,
                dma_trace_sha256=identity.digest(ack / "capture/logs/wn_dma.trace"),
                observer_model_sha256=manifest["model"])


if __name__ == "__main__":
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--capture", action="store_true", help="create two new diagnostic runs")
    for key in ("work", "batch", "observer", "trace", "ack"):
        parser.add_argument(key, type=lambda p: Path(p).resolve())
    print(json.dumps(check(**vars(parser.parse_args())), indent=2, sort_keys=True))
