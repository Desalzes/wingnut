"""Assemble the two registered EXP-075 top levels from byte-checked inputs."""

import csv
from hashlib import file_digest, sha256
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
STREAM = HERE.parent / "snax-stream"
PACK = HERE.parent / "snax-pack"
PROTOCOL = "37bdb22545e1453f9d649166c419569c1a5ff529a7e763e01e6e1cfefb9187d7"
SHELL = ("types.sv", "scratch.sv", "shell.sv")
GENERATED = ("snax_alu_Streamer.sv", "snax_alu_streamer_wrapper.sv")
PINS = ("clk_i", *(f"req_data_i[{i}]" for i in range(64)), "rst_ni", "req_valid_i",
        "rsp_ready_i", "allow_read_i", *(f"rsp_data_o[{i}]" for i in range(64)),
        "allow_write_i", "req_ready_o", "rsp_valid_o", "rsp_error_o")


def require(ok, message):
    if not ok:
        raise ValueError(message)


def digest(path):
    require(path.is_file() and not path.is_symlink(), f"not a regular file: {path}")
    with path.open("rb") as f:
        return file_digest(f, "sha256").hexdigest()


def pin(path, expected):
    require(path.is_file() and not path.is_symlink(), f"invalid source: {path}")
    data = path.read_bytes()
    require(sha256(data).hexdigest() == expected, f"wrong source: {path}")
    return data


def encode(value):
    return (json.dumps(value, sort_keys=True, indent=2, allow_nan=False) + "\n").encode()


def write(path, data):
    with path.open("xb") as f:
        f.write(data)


SPEC = json.loads(pin(HERE / "protocol.json", PROTOCOL))


def constraints(suite):
    csv_text = pin(HERE / "pins.csv", SPEC["pins_sha256"]).decode("ascii")
    csv_rows = list(csv.DictReader(csv_text.splitlines()))
    db = json.loads(pin(suite / "share/trellis/database/ECP5/LFE5U-25F/iodb.json",
                        SPEC["iodb_sha256"]))
    return make_lpf(csv_rows, db)


def make_lpf(rows, db):
    def key(p):
        return (p["row"], p["col"], p["pio"])

    sites = db["packages"]["CABGA381"]
    desc = {key(p): p for p in db["pio_metadata"]}
    require(len(desc) == len(db["pio_metadata"]), "ambiguous PIOs")
    usable = sorted((entry["bank"], *key(entry), site)
                    for site, point in sites.items()
                    if not (entry := desc[key(point)]).get("function"))
    require(len(usable) == 139 and len(PINS) == len(set(PINS)) == len(rows) == 137, "pad count")
    chosen = ["B11"] + [site for *_, site in usable[:136]]
    lines = []
    for port, row, site in zip(PINS, rows, chosen, strict=True):
        meta = desc[key(sites[site])]
        func = "PCLKT0_0" if port == "clk_i" else ""
        require(row == dict(port=port, site=site, bank=str(meta["bank"]), row=str(meta["row"]),
                            col=str(meta["col"]), pio=meta["pio"], function=func)
                and meta.get("function", "") == func, "wrong signal or site")
        lines.extend((f'LOCATE COMP "{port}" SITE "{site}";',
                      f'IOBUF PORT "{port}" IO_TYPE=LVCMOS33;'))
    return ("\n".join(lines) + "\n").encode("ascii")


def wrapper(header, body, variant):
    marker = b"  integer csr_log, csr_edge = 0;"
    require(body.count(marker) == 1 and header.endswith(b");\n"), "wrapper boundary")
    rtl = header + body.split(marker)[0] + b"\nendmodule\n"
    require(sha256(rtl).hexdigest() == SPEC["pinned_rtl"][variant], "functional wrapper drift")
    return rtl


def inputs(generated, table, variant, suite):
    require(variant in ("A", "B"), "variant")
    rtl = generated / "rtl"
    pins = SPEC["pinned_rtl"]
    header = pin(rtl / "header.svh", pins["header"])
    body = (PACK / "packer" if variant == "B" else STREAM / "rtl") / "wrapper_body.svh"
    sources = {"types.sv": (HERE / "types.sv").read_bytes()}
    sources.update({k: pin(rtl / k, pins[k]) for k in GENERATED})
    sources["ternary_tile.v"] = pin(table, pins["ternary_tile.v"])
    sources["wn_attachment.sv"] = pin(STREAM / "rtl/wn_attachment.sv", pins["wn_attachment.sv"])
    if variant == "B":
        sources["wn_packer.sv"] = pin(PACK / "packer/wn_packer.sv", pins["wn_packer.sv"])
    sources["snax_alu_wrapper.sv"] = wrapper(header, body.read_bytes(), variant)
    sources.update({k: (HERE / k).read_bytes() for k in SHELL[1:]})
    return sources, constraints(suite)


def stage(generated, table, variant, suite, out):
    files, lpf = inputs(generated, table, variant, suite)
    out.mkdir()
    for name, data in files.items():
        write(out / name, data)
    write(out / "pins.lpf", lpf)
    record = dict(variant=variant, protocol=PROTOCOL, sources=list(files),
                  sha256={k: digest(out / k) for k in [*files, "pins.lpf"]})
    write(out / "sources.json", encode(record))
    return record
