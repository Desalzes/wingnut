"""Check saved CAP-005 stock statistics. No synthesis or submission execution."""

import argparse
import json
from pathlib import Path
import re

HERE = Path(__file__).resolve().parent
FIXTURES = (HERE / "fixtures/run1.txt", HERE / "fixtures/run2.txt")
EXPECTED = {"LUT4": 57, "TRELLIS_FF": 31, "PFUMX": 22, "L6MUX21": 10}
MARKER = "3. Printing statistics."
TOP = "=== credit_skid_buffer ==="
VERSION = "Yosys 0.72+19 (git sha1 d7ebcc3a7, Release, Clang /usr/bin/clang++ 21.1.8)"
FIELDS = ("wires", "wire bits", "public wires", "public wire bits", "ports", "port bits", "cells")


def final_cells(text):
    """Parse the pinned command's final local count, ignoring earlier pass counts."""
    lines = [s.strip() for s in text.splitlines() if s.strip()]
    # synth_ecp5 also prints a nested 2.51 report for this same module.
    sections = [s for s in lines if re.fullmatch(r"[0-9]+\. Printing statistics\.", s)]
    if sections != [MARKER] or sum(s.startswith("End of script.") for s in lines) != 1:
        raise ValueError("Expected one final stat and one completed script")
    report = lines[lines.index(MARKER) + 1:]
    heading = [TOP, "+----------Local Count, excluding submodules.", "|"]
    if report[:len(heading)] != heading or len(report) < len(heading) + len(FIELDS) + 3:
        raise ValueError("Missing or incomplete local cell report")
    if (not re.fullmatch(r"End of script\. Logfile hash: [a-f0-9]{10}, time: .+", report[-3])
            or report[-2] != VERSION or not report[-1].startswith("Time spent: ")):
        raise ValueError("Unexpected Yosys footer or version")

    body = report[len(heading):-3]
    for field, line in zip(FIELDS, body[:len(FIELDS)], strict=True):
        if not re.fullmatch(r"[0-9]+\s+" + field, line):
            raise ValueError(f"Expected a numeric {field} row")
    total = int(body[len(FIELDS) - 1].split()[0])
    cells = {}
    for line in body[len(FIELDS):]:
        match = re.fullmatch(r"([0-9]+)\s+([A-Za-z_][A-Za-z_0-9]*)", line)
        if not match or match[2] in cells:
            raise ValueError("Malformed or duplicate cell row")
        cells[match[2]] = int(match[1])
    if sum(cells.values()) != total:
        raise ValueError("Reported total disagrees with cell rows")
    return cells


def check_stock(text):
    """Require the exact stock inventory before computing either derived value."""
    cells = final_cells(text)
    if cells != EXPECTED:
        raise ValueError(f"Unexpected stock cell inventory: {cells}")
    return {
        "cells": cells,
        "total": sum(cells.values()),
        "cost": cells["LUT4"] + 2 * cells["TRELLIS_FF"],
        "wiring_proxy": cells["PFUMX"] + cells["L6MUX21"],
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("logs", type=Path, nargs="*", help="Defaults to the two saved excerpts")
    records = []
    for path in parser.parse_args().logs or FIXTURES:
        try:
            records.append(check_stock(path.read_text(encoding="utf-8")))
        except (OSError, ValueError) as exc:
            parser.error(f"{path.name}: {exc}")
    print(json.dumps(records, sort_keys=True))
