"""EXP-073 installed HDL, source bindings and retained Verilator hierarchy.

Read only. This checks the pinned generator's files and dependency records.
Executable identity, warnings and dynamic behavior require separate evidence.
"""
import argparse
import json
from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve().parent
KIT = HERE.parent / "snax-stream"
sys.path[:0] = [str(HERE), str(KIT)]
import attach
from attach import digest, require
from rtl import elaboration as rtl
from rtl.test_elaboration import CASES

# Relative paths and exact bytes of all project HDL in the first elaboration.
# Never open an absolute dependency path or infer a source hash from its size.
NAMES = "6ce871f95f0f45e06d62ce1b64bb23f75d99ffba4698173f68e70d772e4f28c3"
SOURCES = "cf23dead4b0cbeebc9f37d275ff853758a61fea29047472235d3fca232ef5e25"
HEADERS = {
    rtl.ROOT: "6351c743725d86924d3bdc805d6408643f969d123a5f26623523d2e503566b63",
    rtl.SRAM: "6ffbcff4f0f3801c6a5ba9e093aa5301a935fa3af82d9fb549a4c56bcf4f9704",
}
PREPARED = {
    "hw/chisel/src/main/scala/snax/readerWriter/Reader.scala":
        "4a5ed3473dd1e25891459fa4e5755c60cf2b2e2417864ef62fd79f5bbb14a7bb",
    "hw/chisel/src/main/scala/snax/utils/ComplexQueue.scala":
        "220b11f3ce49c696e3cd5fca652c406011378dddd0c04465aaa6958fa5302c9d",
}
RECEIPTS = ("overlay.json", "observer.json", "packer.json")


def fingerprint(value):
    return digest(json.dumps(value, sort_keys=True).encode())


def overlay(data):
    for name in RECEIPTS[:2]:
        require(digest(data[name]) == attach.INPUTS[name], "changed " + name)
    return json.loads(data["overlay.json"])


def dependencies(data):
    prefix = data[rtl.STAMP].partition(rtl.CFG.encode())[0]
    sizes, external = {}, []
    for line in data[rtl.DEPS].splitlines():
        if not line.startswith(b"S "):
            continue
        match = re.fullmatch(rb'S +(\d+) (?: *\d+ ){4} *\d+ "([^"]+)"', line)
        require(match, "malformed dependency")
        size, path = int(match[1]), match[2]
        if path == b"work-vlt/files":
            require(size == len(data[rtl.FILES]), "response file size")
            external.append("files")
        elif Path(path.decode()).name in ("verilator_bin", "verilated_std.sv", "verilated_std_waiver.vlt"):
            external.append(Path(path.decode()).name)
        else:
            require(path.startswith(prefix), "mixed dependency roots")
            key = path[len(prefix):].decode()
            require(key not in sizes, "duplicate dependency")
            sizes[key] = size
    require(sorted(external) == ["files", "verilated_std.sv", "verilated_std_waiver.vlt", "verilator_bin"],
            "tool dependency inventory")
    require(fingerprint(sorted(sizes)) == NAMES, "HDL dependency inventory")
    return sizes


def inputs(sx):
    sx = Path(sx).resolve(strict=True)
    data = {name: attach.private(sx.parent / name) for name in RECEIPTS}
    keys = set(rtl.PINS) | set(rtl.POST) | set(overlay(data)) | set(PREPARED)
    data.update({key: rtl.read(sx, key) for key in keys})
    data.update({key: rtl.read(sx, key) for key in dependencies(data) if key not in data})
    return data


def installed(data):
    """Check actual selection first, then recover the exact pre-packer inputs."""
    top, bench = data[rtl.TOP], data[rtl.HARNESS]
    rtl.need(rtl.compact(top.decode()),
             "mode_we=write_csr&&snax_req_addr_i==13;",
             "pack_poll=snax_req_addr_i==16&&!snax_req_write_i;",
             "pack_launch=snax_req_addr_i==15&&snax_req_write_i&&snax_req_data_i==1;",
             "status_data<=pack_poll?pack_status:status;", "pack_start=accepted&&pack_launch;",
             "wn_packeri_pack(", ".active(pack_active)", ".start(pack_start)",
             "snax_tcdm_req_o=pack_active?pack_req:tcdm_req_o;",
             "pack_rsp=pack_active?snax_tcdm_rsp_i:'0;",
             "tcdm_rsp_i=pack_active?'0:snax_tcdm_rsp_i;", "mover_rsp=tcdm_rsp_i;",
             "mover_rsp[0].q_ready=!pack_active&&gate_ready;",
             "tcdm_req_o[0].q_valid=!pack_active&&gate_valid;",
             ".rd_rsp(tcdm_rsp_i[0].p_valid)", ".wr_rsp(tcdm_rsp_i[1].p_valid)")
    for source in (KIT / "rtl/banks.svh", KIT / "diagnostics/dma.svh", HERE / "owners/ports.svh"):
        require(bench.count(source.read_bytes()) == 1, "probe " + source.name)
    before, observed = attach.original(top, bench)
    receipt = attach.record({attach.TOP: top, attach.TB: bench})
    require(data["packer.json"] == (json.dumps(receipt, indent=2, sort_keys=True)+"\n").encode(),
            "packer receipt")
    return before, observed, receipt


def hierarchy(data):
    hier = data[rtl.ROOT].decode().replace("__DOT__", ".")
    acc = "testharness.i_snax_alu_cluster.i_snax_core_0_acc_0_snax_alu."
    pack = acc + "i_pack."
    rtl.need(hier, "VlUnpacked<QData/*63:0*/, 8> "+pack+"stage;",
             "CData/*4:0*/ "+pack+"block_row;", "CData/*2:0*/ "+pack+"block_group;",
             "CData/*2:0*/ "+pack+"lane;", "VlWide<7>/*195:0*/ "+acc+"pack_req;",
             "VlWide<5>/*131:0*/ "+acc+"pack_rsp;", "QData/*34:0*/ testharness.wno_state;",
             acc+"csr_log;", acc+"wn_trace_fd;", "testharness.wno_fd;",
             "testharness.bank_log;", "testharness.wn_dma_log;")
    for state in ("started", "done", "illegal", "pending", "header", "writing"):
        rtl.need(hier, "CData/*0:0*/ "+pack+state+";")
    targets = re.findall(rb'(?m)^T +(\d+) (?: *\d+ ){4} *\d+ "work-vlt//([^"]+)"$', data[rtl.DEPS])
    for key, expected in HEADERS.items():
        bound = [int(n) for n, filename in targets if filename == Path(key).name.encode()]
        require(bound == [len(data[key])], "hierarchy binding " + key)
        require(digest(data[key]) == expected, "hierarchy fingerprint " + key)
    sizes = dependencies(data)
    manifest = {}
    for key, size in sizes.items():
        require(key in data and size == len(data[key]), "dependency size " + key)
        manifest[key] = [size, digest(data[key])]
    require(fingerprint(manifest) == SOURCES, "HDL source fingerprint")
    return dict(hdl_files=len(sizes), hdl_bytes=sum(sizes.values()), hdl_sha256=SOURCES,
                headers_sha256=HEADERS.copy(), stage_words=8,
                wrapper_bytes=sizes[rtl.TOP], harness_bytes=sizes[rtl.HARNESS])


def topology(data):
    original, observed, receipt = installed(data)
    pins = rtl.PINS | overlay(data) | PREPARED
    raw = {k: rtl.normalize(k, data[k]) for k in pins}
    text = {k: rtl.compact(v.decode()) for k, v in raw.items()}
    # Only use the authenticated original for the historical CSR and tile
    # checks. Size bindings and postbuild checks must use the installed bytes.
    base = raw | {rtl.TOP: original, rtl.HARNESS: observed}
    old = text | {rtl.TOP: rtl.compact(original.decode())}
    report = dict(geometry=rtl.geometry(text), queues=rtl.queues(text[rtl.MODEL]),
                  csr=rtl.csr(old, raw[rtl.HEADER].decode()) | dict(pack_start=975, pack_status=976),
                  attachment=rtl.attachment(old, base) | receipt)
    pins.update({rtl.TOP: receipt["installed"][attach.TOP],
                 rtl.HARNESS: receipt["installed"][attach.TB]})
    for name, expected in pins.items():
        require(digest(raw[name]) == expected, "unexpected source digest " + name)
    report["pins_sha256"] = fingerprint(pins)
    report["verilator"] = rtl.postbuild(raw, data) | hierarchy(data)
    return report


def check(sx: Path) -> dict:
    return topology(inputs(sx))


NEW_CASES = (
    (rtl.TOP, "pack_active ? pack_req : tcdm_req_o", "tcdm_req_o", "equation"),
    (rtl.TOP, "pack_active ? snax_tcdm_rsp_i : '0", "snax_tcdm_rsp_i", "equation"),
    (rtl.TOP, "pack_active ? '0 : snax_tcdm_rsp_i", "snax_tcdm_rsp_i", "equation"),
    (rtl.TOP, "pack_poll ? pack_status : status", "status", "equation"),
    (rtl.TOP, "snax_req_addr_i == 15 &&", "snax_req_addr_i == 14 &&", "equation"),
    (rtl.TOP, "if (reply != due", "if (reply == due", "attachment"),
    (rtl.HARNESS, "wn_owners.trace", "wrong.trace", "probe ports"),
    (rtl.HARNESS, "wn_banks.trace", "wrong.trace", "probe banks"),
    (rtl.HARNESS, "wn_dma.trace", "wrong.trace", "probe dma"),
    (rtl.ROOT, "i_pack__DOT__stage;", "i_pack__DOT__spare;", "equation"),
    (rtl.ROOT, "i_pack__DOT__pending;", "i_pack__DOT__ignored;", "equation"),
    (rtl.ROOT, "wno_state;", "wno_wrong;", "equation"),
    # Installed wrapper and core sizes recorded by this pinned generator.
    (rtl.DEPS, "S     78234 ", "S     78233 ", "source binding"),
    (rtl.DEPS, "S     94308 ", "S     94307 ", "dependency size"),
    ("hw/snitch/src/snitch.sv", "Snitch Integer Core", "Snitch Altered Core", "HDL source"),
    ("packer.json", "installed", "stale", "packer receipt"),
    ("observer.json", "monitor", "unknown", "changed observer"),
    ("overlay.json", "tb_memory_axi", "tb_memory_alt", "changed overlay"),
)


def exercise(sx: Path) -> dict:
    """Change isolated in-memory copies only, including the historical 31 sites."""
    data = inputs(sx)
    original = topology(data)
    prefix = data[rtl.STAMP].partition(rtl.CFG.encode())[0]
    relocated = b"/" + b"x" * (len(prefix)-2) + b"/"
    for key in (rtl.STAMP, rtl.FILES, rtl.DEPS):
        data[key] = data[key].replace(prefix, relocated)
    require(original == topology(data), "location affects structure")
    require(len(CASES) == 31, "changed historical controls")
    for name, before, after, why in (*CASES, *NEW_CASES):
        # Changed wrapper or tile bytes can fail authentication before the
        # historical checker sees the pre-packer source.
        if name == rtl.TOP and why in ("hierarchy", "digest"):
            why = "attachment"
        if name == rtl.TOP and why in ("embedded tile", "embedded source"):
            why = "changed integration"
        require(before.encode() in data[name], "missing mutation site " + before)
        changed = data[name].replace(before.encode(), after.encode(), 1)
        try:
            topology(data | {name: changed})
        except ValueError as exc:
            require(why in str(exc), f"wrong rejection for {before}: {exc}")
        else:
            raise ValueError("accepted mutation " + before)
    require(original == topology(data), "controls changed inputs")
    return dict(relocated=True, historical=len(CASES), added=len(NEW_CASES),
                rejected=len(CASES)+len(NEW_CASES))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snax_cluster", type=Path)
    parser.add_argument("--controls", action="store_true")
    args = parser.parse_args()
    print(json.dumps((exercise if args.controls else check)(args.snax_cluster), sort_keys=True))
