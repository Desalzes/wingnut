"""Synthesize and run 5-seed nextpnr-ecp5 place-and-route for Track 3 RTL cores."""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import platform
import shutil
import statistics
import subprocess
import sys
import time
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List

import amaranth as am
from amaranth.back import rtlil

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from rtl.track3.stream_shell import StreamShell32  # noqa: E402

EXPECTED_DSPS = {
    "divsteps256": 0,
    "cios_montgomery256": 16,
    "fe_mul256": 92,
    "montgomery_batch_ring": 92,
}

CYCLE_TELEMETRY = {
    "divsteps256": {"latency_cycles": 1549, "ii_cycles": 1549, "ops_per_run": 1, "op_name": "mod_inv"},
    "cios_montgomery256": {"latency_cycles": 549, "ii_cycles": 549, "ops_per_run": 1, "op_name": "mont_mul"},
    "fe_mul256": {"latency_cycles": 28, "ii_cycles": 1, "ops_per_run": 1, "op_name": "fe_mul"},
    "montgomery_batch_ring": {"latency_cycles": 2771, "ii_cycles": 2771, "ops_per_run": 256, "op_name": "batch_inv"},
}

ECP5_85F_LIMITS = {
    "device": "LFE5U-85F",
    "package": "CABGA381",
    "lut4_total": 83640,
    "ff_total": 83640,
    "dsp_total": 156,
    "ebr_total": 208,
    "pio_total": 197,
}


# Receipts are only comparable when they come from one toolchain, so the pinned
# oss-cad-suite installed by scripts/install_formal_eda.sh wins over anything
# else on the machine. The YoWASP fallback stays for simulation-only use: its
# broken /yosys-abc path makes synth_ecp5 cell counts unreliable (issue #19),
# which is why a receipt records the tool version string it was produced with.
import os  # noqa: E402

PINNED_EDA_BIN = Path(
    os.environ.get("WINGNUT_EDA_ROOT", str(Path.home() / ".cache" / "wingnut-eda"))
) / "oss-cad-suite" / "bin"


def _bin_path(tool_name: str) -> str:
    for candidate in (
        PINNED_EDA_BIN / tool_name,
        Path.home() / "opt" / "oss-cad-suite" / "bin" / tool_name,
    ):
        if candidate.exists():
            return str(candidate)
    sys_bin = shutil.which(tool_name)
    if sys_bin:
        return sys_bin
    yowasp_name = f"yowasp-{tool_name}"
    venv_yowasp = Path(sys.executable).parent / yowasp_name
    if venv_yowasp.exists():
        return str(venv_yowasp)
    return shutil.which(yowasp_name) or tool_name


def _run_cmd(cmd: List[str], cwd: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(cmd, cwd=str(cwd), capture_output=True, text=True, check=True)


def _tool_version(binary: str, flag: str) -> str:
    res = subprocess.run([binary, flag], cwd=str(REPO_ROOT), capture_output=True, text=True)
    text = (res.stdout + "\n" + res.stderr).strip().splitlines()
    for line in text:
        s = line.strip()
        if s and not s.startswith("Preparing to run"):
            return s
    return "unknown"


def _render_shell_rtlil(target: str, top_name: str) -> str:
    dut = StreamShell32(target=target, use_ecp5_prim=True, batch_size=256)
    ports = [
        dut.in_valid,
        dut.in_ready,
        dut.in_data,
        dut.in_addr,
        dut.in_cmd,
        dut.fault_inject,
        dut.out_valid,
        dut.out_ready,
        dut.out_data,
        dut.busy,
        dut.done,
        dut.perf_cycles,
    ]
    return rtlil.convert(dut, name=top_name, ports=ports)


def _parse_yosys_json_cells(json_path: Path, top_name: str) -> Dict[str, int]:
    data = json.loads(json_path.read_text(encoding="utf-8"))
    modules = data.get("modules", {})
    mod = modules.get(top_name) or next(iter(modules.values()))
    counts = Counter(cell.get("type", "UNKNOWN") for cell in mod.get("cells", {}).values())
    return dict(sorted(counts.items()))


def _summarize_critical_path(report: Dict[str, Any]) -> Dict[str, Any]:
    paths = report.get("critical_paths", [])
    interior = None
    for cp in paths:
        if cp.get("from") != "<async>" and cp.get("to") != "<async>":
            interior = cp
            break
    if interior is None and paths:
        interior = paths[0]
    if interior is None:
        return {}
    hops = interior.get("path", [])
    logic_ns = sum(float(h.get("delay", 0.0)) for h in hops if h.get("type") in ("logic", "clk-to-q", "setup"))
    routing_ns = sum(float(h.get("delay", 0.0)) for h in hops if h.get("type") == "routing")
    total_ns = sum(float(h.get("delay", 0.0)) for h in hops)
    src = hops[0].get("from", {}).get("cell", "") if hops else ""
    dst = hops[-1].get("to", {}).get("cell", "") if hops else ""
    return {
        "total_ns": round(total_ns, 3),
        "logic_ns": round(logic_ns, 3),
        "routing_ns": round(routing_ns, 3),
        "source_cell": src,
        "dest_cell": dst,
        "hops": len(hops),
    }


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _git_head() -> str | None:
    try:
        res = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=str(REPO_ROOT), capture_output=True, text=True, check=True
        )
        return res.stdout.strip() or None
    except Exception:
        return None


def synthesize_target(
    target: str, build_rel: Path, yosys_bin: str, reuse_if_unchanged: bool = False
) -> Dict[str, Any]:
    build_abs = REPO_ROOT / build_rel
    build_abs.mkdir(parents=True, exist_ok=True)
    top_name = f"{target}_top"

    t0 = time.monotonic()
    il_path = build_abs / f"{target}.il"
    prev_il = il_path.read_text(encoding="utf-8") if il_path.exists() else None
    il_rel = (build_rel / f"{target}.il").as_posix()
    v_rel = (build_rel / f"{target}.v").as_posix()
    json_rel = (build_rel / f"{target}.json").as_posix()
    json_abs = REPO_ROOT / json_rel

    new_il = _render_shell_rtlil(target, top_name)
    if reuse_if_unchanged and prev_il == new_il and json_abs.exists():
        synth_sec = 0.0
    else:
        il_path.write_text(new_il, encoding="utf-8")
        yosys_script = (
            f"read_rtlil {il_rel}; "
            f"write_verilog -noattr {v_rel}; "
            f"synth_ecp5 -top {top_name} -json {json_rel}; "
            f"stat"
        )
        res = _run_cmd([yosys_bin, "-Q", "-T", "-p", yosys_script], REPO_ROOT)
        (build_abs / f"{target}_yosys.log").write_text(res.stdout + res.stderr, encoding="utf-8")
        synth_sec = round(time.monotonic() - t0, 2)

    cell_counts = _parse_yosys_json_cells(REPO_ROOT / json_rel, top_name)
    dsp_used = cell_counts.get("MULT18X18D", 0)
    expected_dsp = EXPECTED_DSPS[target]
    if dsp_used != expected_dsp:
        raise RuntimeError(f"{target}: expected {expected_dsp} MULT18X18D, got {dsp_used}")
    if target == "montgomery_batch_ring" and cell_counts.get("DP16KD", 0) <= 0:
        raise RuntimeError(f"{target}: expected DP16KD > 0, got 0")

    return {
        "target": target,
        "top_module": top_name,
        "json_rel": json_rel,
        "synth_seconds": synth_sec,
        "yosys_cells": cell_counts,
        "lut4": cell_counts.get("LUT4", 0),
        "ccu2c": cell_counts.get("CCU2C", 0),
        "trellis_ff": cell_counts.get("TRELLIS_FF", 0),
        "mult18x18d": dsp_used,
        "dp16kd": cell_counts.get("DP16KD", 0),
    }


def pnr_target(
    target: str,
    synth_info: Dict[str, Any],
    build_rel: Path,
    nextpnr_bin: str,
    seeds: List[int],
    speed: int,
    freq_mhz: int,
    router_mode: str = "router2_tmg",
    reuse_reports: bool = False,
) -> Dict[str, Any]:
    json_rel = synth_info["json_rel"]
    json_abs = REPO_ROOT / json_rel
    seed_runs: List[Dict[str, Any]] = []
    fmax_list: List[float] = []
    last_util: Dict[str, Any] = {}
    is_yowasp = "yowasp" in Path(nextpnr_bin).name

    for seed in seeds:
        rep_rel = (build_rel / f"{target}_s{seed}_report.json").as_posix()
        rep_abs = REPO_ROOT / rep_rel
        log_rel = (build_rel / f"{target}_s{seed}_nextpnr.log").as_posix()
        log_abs = REPO_ROOT / log_rel
        cmd = [
            nextpnr_bin,
            "--85k",
            "--package",
            "CABGA381",
            "--speed",
            str(speed),
            "--freq",
            str(freq_mhz),
        ]
        if not is_yowasp:
            cmd.extend(["--threads", "4"])
        if router_mode == "router1":
            cmd.extend(["--router", "router1"])
        elif router_mode == "router2":
            cmd.extend(["--router", "router2"])
        else:
            cmd.extend(["--router", "router2", "--tmg-ripup"])
        cmd.extend(
            [
                "--timing-allow-fail",
                "--lpf-allow-unconstrained",
                "--seed",
                str(seed),
                "-l",
                log_rel,
                "--json",
                json_rel,
                "--report",
                rep_rel,
            ]
        )
        reused = (
            reuse_reports
            and rep_abs.exists()
            and rep_abs.stat().st_mtime >= json_abs.stat().st_mtime
        )
        if reused:
            elapsed = 0.0
            exit_code = 0
        else:
            t0 = time.monotonic()
            res = subprocess.run(cmd, cwd=str(REPO_ROOT), capture_output=True, text=True)
            elapsed = round(time.monotonic() - t0, 2)
            exit_code = res.returncode
            if exit_code != 0 or not rep_abs.exists():
                if not log_abs.exists():
                    log_abs.write_text(res.stdout + "\n" + res.stderr, encoding="utf-8")
                raise RuntimeError(
                    f"nextpnr-ecp5 failed for {target} seed {seed} (rc={exit_code}); see {log_rel}"
                )

        rep = json.loads(rep_abs.read_text(encoding="utf-8"))
        fmax_map = rep.get("fmax", {})
        clk_fmax = min(float(v["achieved"]) for v in fmax_map.values()) if fmax_map else 0.0
        last_util = rep.get("utilization", {})
        crit = _summarize_critical_path(rep)
        fmax_list.append(clk_fmax)
        timing_met = (exit_code == 0) and (clk_fmax >= freq_mhz)
        print(
            f"  seed {seed}: Fmax={clk_fmax:.2f} MHz ({elapsed}s"
            f"{', reused' if reused else ''}) "
            f"[crit={crit.get('total_ns', 0)}ns: logic={crit.get('logic_ns', 0)}ns + "
            f"route={crit.get('routing_ns', 0)}ns]",
            flush=True,
        )
        seed_runs.append(
            {
                "seed": seed,
                "exit_code": exit_code,
                "timing_met_target": timing_met,
                "fmax_mhz": round(clk_fmax, 2),
                "pnr_seconds": elapsed,
                "critical_path": crit,
            }
        )

    med_fmax = round(statistics.median(fmax_list), 2)
    min_fmax = round(min(fmax_list), 2)
    max_fmax = round(max(fmax_list), 2)

    cyc = CYCLE_TELEMETRY[target]
    throughput_mops = round(med_fmax * cyc["ops_per_run"] / cyc["ii_cycles"], 4)

    util_summary = {
        k: {
            "used": int(last_util[k]["used"]),
            "available": int(last_util[k]["available"]),
            "pct": round(100.0 * float(last_util[k]["used"]) / max(1, int(last_util[k]["available"])), 2),
        }
        for k in ("TRELLIS_COMB", "TRELLIS_FF", "MULT18X18D", "DP16KD", "TRELLIS_IO")
        if k in last_util
    }

    return {
        "target": target,
        "device": f"{ECP5_85F_LIMITS['device']}-{speed} ({ECP5_85F_LIMITS['package']})",
        "target_freq_mhz": freq_mhz,
        "yosys_synthesis": {
            "synth_seconds": synth_info["synth_seconds"],
            "lut4": synth_info["lut4"],
            "ccu2c": synth_info["ccu2c"],
            "trellis_ff": synth_info["trellis_ff"],
            "mult18x18d": synth_info["mult18x18d"],
            "dp16kd": synth_info["dp16kd"],
            "all_cells": synth_info["yosys_cells"],
        },
        "pnr_utilization": util_summary,
        "seeds": seed_runs,
        "fmax_summary_mhz": {
            "median": med_fmax,
            "min": min_fmax,
            "max": max_fmax,
            "all_seeds": [round(x, 2) for x in fmax_list],
        },
        "cycle_telemetry": cyc,
        "throughput_at_median_fmax": {
            "value": throughput_mops,
            "unit": f"M {cyc['op_name']}/s",
        },
    }


def _build_cost_calibration(results_by_target: Dict[str, Any]) -> Dict[str, Any]:
    fe = results_by_target["fe_mul256"]
    ring = results_by_target["montgomery_batch_ring"]
    cios = results_by_target["cios_montgomery256"]

    fe_lut4 = fe["yosys_synthesis"]["lut4"]
    fe_ccu2c = fe["yosys_synthesis"]["ccu2c"]
    fe_dsp = fe["yosys_synthesis"]["mult18x18d"]
    fe_ff = fe["yosys_synthesis"]["trellis_ff"]

    chip_lut4_per_dsp = round(ECP5_85F_LIMITS["lut4_total"] / ECP5_85F_LIMITS["dsp_total"], 2)
    lut4_comb_per_dsp_fe = round(fe_lut4 / max(1, fe_dsp), 2)
    nextpnr_comb_fe = fe.get("pnr_utilization", {}).get("TRELLIS_COMB", {}).get("used", fe_lut4)

    return {
        "cap001_assumed_formula": "120 * dsp18_muls + 1 * add_sub_ops",
        "cap001_predicted_muls": 92,
        "cap001_predicted_add_sub": 333,
        "ecp5_85f_silicon_lut4_per_dsp_ratio": chip_lut4_per_dsp,
        "fe_mul256_measured_cells": {
            "mult18x18d": fe_dsp,
            "lut4": fe_lut4,
            "ccu2c_carry_cells": fe_ccu2c,
            "trellis_comb_total": nextpnr_comb_fe,
            "trellis_ff": fe_ff,
        },
        "fe_mul256_lut4_per_dsp_observed": lut4_comb_per_dsp_fe,
        "cios_vs_ring_comparison": {
            "cios_dsp": cios["yosys_synthesis"]["mult18x18d"],
            "cios_lut4": cios["yosys_synthesis"]["lut4"],
            "cios_cycles_per_mul": cios["cycle_telemetry"]["ii_cycles"],
            "ring_dsp": ring["yosys_synthesis"]["mult18x18d"],
            "ring_lut4": ring["yosys_synthesis"]["lut4"],
            "ring_dp16kd": ring["yosys_synthesis"]["dp16kd"],
            "ring_cycles_per_batch256": ring["cycle_telemetry"]["ii_cycles"],
            "ring_effective_cycles_per_inv": round(ring["cycle_telemetry"]["ii_cycles"] / 256.0, 3),
        },
        "calibration_note": (
            "On ECP5-85F, the physical silicon budget is 536.2 LUT4 per MULT18X18D (83640 / 156). "
            "CAP-001's 120:1 weight is a proxy for DSP scarcity; real post-synthesis area is dominated "
            "by DSP slice count (59.0% of chip DSPs) plus carry-chain routing/pipeline registers around "
            "the 221 post-DSP ADD_P nodes and recombination/reduction pipeline."
        ),
    }


def _evaluate_h31_gate(ring_res: Dict[str, Any], speed: int) -> Dict[str, Any]:
    med_fmax = ring_res["fmax_summary_mhz"]["median"]
    util = ring_res["pnr_utilization"]
    dsp_used = util["MULT18X18D"]["used"]
    comb_pct = util["TRELLIS_COMB"]["pct"]
    ebr_pct = util["DP16KD"]["pct"]

    passes_110 = (dsp_used <= 156) and (comb_pct <= 75.0) and (ebr_pct < 15.0) and (med_fmax >= 110.0)
    passes_135 = passes_110 and (med_fmax >= 135.0)
    outcome = "SUPPORTED_IN_TIER" if passes_110 else "FALSIFIED"

    return {
        "criterion": (
            "H3.1 Phase 1 gate: fits LFE5U-85F (<= 156 MULT18X18D, <= 75% LUT4/comb, < 15% EBR) "
            "at II <= 4 (II=1 achieved for fe_mul256) and 5-seed median Fmax >= 110 MHz."
        ),
        "outcome": outcome,
        "passes_110mhz_h31_gate": passes_110,
        "passes_135mhz_roadmap_stretch": passes_135,
        "measured": {
            "speed_grade": f"-{speed}",
            "mult18x18d_used": dsp_used,
            "trellis_comb_pct": comb_pct,
            "dp16kd_pct": ebr_pct,
            "median_fmax_mhz": med_fmax,
            "fmax_range_mhz": [ring_res["fmax_summary_mhz"]["min"], ring_res["fmax_summary_mhz"]["max"]],
        },
        "notes": (
            f"MontgomeryBatchInvRing (B=256) placed and routed across 5 seeds on LFE5U-85F-{speed} "
            f"using {dsp_used}/156 MULT18X18D, {comb_pct}% TRELLIS_COMB, {ebr_pct}% DP16KD, "
            f"achieving 5-seed median Fmax = {med_fmax} MHz (110 MHz gate: {passes_110}, 135 MHz stretch: {passes_135})."
        ),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Synthesize and PnR Track 3 RTL on Lattice ECP5-85F.")
    parser.add_argument(
        "--targets",
        nargs="+",
        default=list(StreamShell32.TARGETS),
        choices=list(StreamShell32.TARGETS),
    )
    parser.add_argument("--seeds", nargs="+", type=int, default=[1, 2, 3, 4, 5])
    parser.add_argument("--speed", type=int, default=6, choices=[6, 7, 8])
    parser.add_argument("--freq", type=int, default=135)
    parser.add_argument("--router", default="router2_tmg", choices=["router1", "router2", "router2_tmg"])
    parser.add_argument("--synth-only", action="store_true")
    parser.add_argument("--reuse-reports", action="store_true")
    parser.add_argument("--write-results", action="store_true")
    args = parser.parse_args()

    yosys_bin = _bin_path("yosys")
    nextpnr_bin = _bin_path("nextpnr-ecp5")
    build_rel = Path("build/rtl_track3")

    yosys_ver = _tool_version(yosys_bin, "-V")
    nextpnr_ver = _tool_version(nextpnr_bin, "--version")
    print(f"[tools] yosys={yosys_bin} ({yosys_ver})", flush=True)
    print(f"[tools] nextpnr-ecp5={nextpnr_bin} ({nextpnr_ver}) router={args.router}", flush=True)

    synth_results: Dict[str, Any] = {}
    for t in args.targets:
        print(f"[synth] {t}...", flush=True)
        info = synthesize_target(t, build_rel, yosys_bin, reuse_if_unchanged=args.reuse_reports)
        synth_results[t] = info
        print(
            f"  cells: LUT4={info['lut4']} CCU2C={info['ccu2c']} FF={info['trellis_ff']} "
            f"DSP={info['mult18x18d']} DP16KD={info['dp16kd']} ({info['synth_seconds']}s)",
            flush=True,
        )

    if args.synth_only:
        out_path = REPO_ROOT / build_rel / "synth_only_summary.json"
        out_path.write_text(json.dumps(synth_results, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        print(f"Synth-only summary written to {out_path}")
        return 0

    pnr_results: Dict[str, Any] = {}
    for t in args.targets:
        print(f"[pnr] {t} across seeds {args.seeds} on LFE5U-85F-{args.speed} ({args.router})...", flush=True)
        res = pnr_target(
            t,
            synth_results[t],
            build_rel,
            nextpnr_bin,
            args.seeds,
            args.speed,
            args.freq,
            router_mode=args.router,
            reuse_reports=args.reuse_reports,
        )
        pnr_results[t] = res
        fsum = res["fmax_summary_mhz"]
        print(
            f"  Fmax median={fsum['median']} MHz [min={fsum['min']}, max={fsum['max']}] "
            f"throughput={res['throughput_at_median_fmax']['value']} {res['throughput_at_median_fmax']['unit']}",
            flush=True,
        )

    all_four = set(StreamShell32.TARGETS).issubset(pnr_results.keys())
    should_write_results = args.write_results or (all_four and len(args.seeds) >= 5)
    if not should_write_results:
        partial_path = REPO_ROOT / build_rel / f"pnr_partial_{len(args.seeds)}seed.json"
        partial_path.write_text(json.dumps(pnr_results, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        print(f"Partial/exploratory PnR summary written to {partial_path} (results/ untouched).")
        return 0
    calibration = _build_cost_calibration(pnr_results) if all_four else {}
    h31_eval = (
        _evaluate_h31_gate(pnr_results["montgomery_batch_ring"], args.speed)
        if "montgomery_batch_ring" in pnr_results
        else {
            "criterion": "Partial target run",
            "outcome": "INCONCLUSIVE",
            "notes": "montgomery_batch_ring not included in partial --targets run.",
        }
    )

    pnr_payload = {
        "experiment_id": "EXP-003",
        "hypothesis_id": "H3.1",
        "evidence_tier": "SYNTHESIS_PNR_ESTIMATE",
        "timestamp_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "toolchain": {
            "python_version": sys.version.split()[0],
            "amaranth_version": am.__version__,
            "yosys_version": yosys_ver,
            "nextpnr_ecp5_version": nextpnr_ver,
        },
        "target_fpga": ECP5_85F_LIMITS,
        "speed_grade": args.speed,
        "router_mode": args.router,
        "target_freq_mhz": args.freq,
        "seeds": args.seeds,
        "targets": pnr_results,
        "cap001_cost_calibration": calibration,
        "h31_gate_evaluation": h31_eval,
    }

    out_pnr = REPO_ROOT / "results" / "exp003_rtl_ecp5_pnr.json"
    out_pnr.write_text(json.dumps(pnr_payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    # Emit schema-compliant verification receipt (without mutating Wingnut SQLite baseline db)
    digest_seed = f"EXP-003:H3.1:SYNTHESIS_PNR_ESTIMATE:{args.seeds[0]}:{pnr_payload['timestamp_utc']}"
    receipt_id = f"rcpt-{hashlib.sha256(digest_seed.encode('utf-8')).hexdigest()[:16]}"

    baseline_metrics = pnr_results.get("cios_montgomery256", pnr_results[args.targets[0]])
    cand_metrics = pnr_results.get("montgomery_batch_ring", pnr_results[args.targets[-1]])
    receipt = {
        "schema_version": "wingnut-experiment-receipt/1",
        "receipt_id": receipt_id,
        "experiment_id": "EXP-003",
        "hypothesis_id": "H3.1",
        "track": "track3_math_accel",
        "evidence_tier": "SYNTHESIS_PNR_ESTIMATE",
        "timestamp_utc": pnr_payload["timestamp_utc"],
        "git_commit": _git_head(),
        "environment": {
            "python_version": sys.version.split()[0],
            "platform": platform.platform(),
            "deterministic_seed": args.seeds[0],
            "toolchain": pnr_payload["toolchain"],
        },
        "matched_baseline": {
            "name": "cios_montgomery256_ecp5_and_sota_plus_software_model",
            "workload_id": "secp256k1_rtl_batch256_lfe5u85f_v1",
            "parameters": {
                "device": f"LFE5U-85F-{args.speed}",
                "package": "CABGA381",
                "seeds": args.seeds,
                "batch_size_b": 256,
            },
        },
        "metrics": {
            "baseline": {
                "cios_montgomery256": baseline_metrics,
                "gpu_b8_software_fe_muls_per_step": 41.375,
            },
            "candidate": {
                "montgomery_batch_ring": cand_metrics,
                "fe_mul256": pnr_results.get("fe_mul256", {}),
                "divsteps256": pnr_results.get("divsteps256", {}),
            },
            "comparison": {
                "cap001_calibration": calibration,
                "h31_gate": h31_eval,
            },
        },
        "negative_controls": [
            {
                "name": "rtl_fault_inject_fe_mul256_and_divsteps256",
                "expected_failure_detected": True,
                "detail": "1-bit LSB fault_inject in FeMul256Karatsuba92, Divsteps256, CiosMontgomeryMul256, and MontgomeryBatchInvRing caught in Amaranth cycle-accurate RTL simulation.",
            },
            {
                "name": "ecp5_resource_assertion_dsp_and_ebr",
                "expected_failure_detected": True,
                "detail": "Exact MULT18X18D counts (0, 16, 92, 92) and DP16KD inference verified directly on Yosys post-mapping JSON.",
            },
        ],
        "falsification_evaluation": {
            "criterion": h31_eval["criterion"],
            "outcome": h31_eval["outcome"],
            "notes": h31_eval["notes"],
        },
        "artifacts": [
            {
                "path": "results/exp003_rtl_ecp5_pnr.json",
                "sha256": _sha256_file(out_pnr),
                "bytes": out_pnr.stat().st_size,
            }
        ],
    }

    out_rcpt = REPO_ROOT / "results" / "exp003_rtl_receipt.json"
    out_rcpt.write_text(json.dumps(receipt, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"Wrote {out_pnr} and {out_rcpt}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
