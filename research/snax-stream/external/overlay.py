"""EXP-070 external memory overlay for the pinned SNAX testbench only.

Call apply(Path(snax_root)) on a fresh disposable checkout before Verilation.
No extra HDL source or include paths are needed.
"""

import hashlib
from pathlib import Path


PINS = {
    "tb_memory_axi.sv": "d7e19506dfd05b6eae98ec1165e5a0cf290706f8a701f282f7d4770171b19443",
    "tb_memory_regbus.sv": "7ba6caafda0f5bb91d5907f14628dc79b350266a5ab3bcbca8e8e3b948df2c06",
}


def once(text, old, new):
    if text.count(old) != 1:
        raise ValueError(f"Expected one occurrence of {old!r}")
    return text.replace(old, new)


def apply(SX: Path):
    root = SX.resolve(strict=True)
    folder = root / "target/common/test"
    sources = {}
    for name, digest in PINS.items():
        path = folder / name
        if path.resolve(strict=True) != path or not path.is_file() or path.stat().st_nlink != 1:
            raise ValueError(f"Expected private regular file {name}")
        data = path.read_bytes()
        if hashlib.sha256(data).hexdigest() != digest:
            raise ValueError(f"Unexpected stock input {name}")
        sources[name] = data.decode()

    axi = once(sources["tb_memory_axi.sv"], "    .DataWidth (AxiDataWidth),",
               "    .DataWidth (AxiDataWidth),\n    .WnWide    (AxiDataWidth == 512),")
    memory = once(sources["tb_memory_regbus.sv"], "  parameter type req_t",
                  "  parameter bit WnWide = 0,\n  parameter type req_t")
    memory = once(memory, "  assign regb.ready = 1;\n", "")
    gate = Path(__file__).with_name("gate.svh").read_text().rstrip()
    memory = once(memory, "  `REG_BUS_ASSIGN_FROM_REQ(regb, req_i)", gate)
    # Both transforms and both source checks must succeed before changing either file.
    (folder / "tb_memory_axi.sv").write_text(axi)
    (folder / "tb_memory_regbus.sv").write_text(memory)
