"""Corrupt copies of a clean EXP-075 observation. Never edit a capture."""

from pathlib import Path
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parent))
import jobs
import readback
from source import encode


def reject(mutation, action, reason):
    try:
        action()
    except ValueError as exc:
        if str(exc) == reason:
            return dict(name=mutation, rejected=reason)
        raise
    raise ValueError(f"missed {mutation}")


def chronology(frames):
    """All three edits preserve accepted memory addresses and values."""
    def altered(frame, edit, label, reason):
        d = dict(frames[frame])
        rows = [list(event) for event in d["01"]]
        edit(rows)
        d["01"] = rows
        return reject(label, lambda: readback.check_mover(frame, d, jobs.memory(frame)[1]), reason)

    def delay_last(rows):
        # Delay the final acknowledgment through the status sampling edge.
        last = max(i for i, row in enumerate(rows) if row[3] & 2)
        target = len(rows) - 3
        for j in (2, 3, 6, 7):
            rows[last][j], rows[target][j] = rows[target][j], rows[last][j]
        rows[last+1][4], rows[target+1][4] = rows[target+1][4], rows[last+1][4]

    def early_writer(rows):
        first = frames[3]["O"][0][0] - rows[0][0]
        for j in (2, 6, 7):
            rows[first][j] = rows[first+1][j]

    def early_reader(rows):
        takes = {t for t, _ in frames[3]["I"]}
        owed = 0
        for i, row in enumerate(rows[:-1]):
            t, allow, valid, grant = row[:4]
            owed += (grant & 1) - (t in takes)
            if owed == 8 and not valid and not allow & 1 and rows[i+1][2] == 1:
                row[2], row[5] = 1, rows[i+1][5]
                return
        raise ValueError("no denied read control")

    return [altered(0, delay_last, "early status", "premature completion"),
            altered(3, early_writer, "empty queue", "writer offer"),
            altered(3, early_reader, "read at full credit", "reader offer")]


def controls(folder):
    _, commands = readback.host(folder, "B")
    readback.internal(folder / "internal.log", commands)
    lines = (folder / "internal.log").read_text().splitlines(keepends=True)
    hits = chronology(readback.split_trace(lines, commands))
    busy = {tuple(row[1:3]) for line in lines if line.startswith("C ")
            and (row := line.split())[3:5] == ["0", "11"]}
    # Alter one accepted read response, a returned strobe, a stalled grant, a CSR
    # status response and a completed mathematical result, independently.
    mutations = (
        ("read payload", lambda t: t[0] == "M" and t[7] == "01", 11, 16, "return identity"),
        ("read acknowledgment", lambda t: t[0] == "M" and t[7] == "01", 7, 2, "return identity"),
        ("stall grant", lambda t: t[0] == "M" and t[5:7] == ["01", "00"], 6, 2, "service"),
        ("delayed status", lambda t: t[0] == "R" and tuple(t[1:3]) not in busy, 3, 16, "CSR trace"),
        ("immediate busy", lambda t: t[0] == "R" and tuple(t[1:3]) in busy, 3, 16, "CSR trace"),
        ("one-bit dot", lambda t: t[0] == "O", 3, 16, "tile data or order"),
        ("converter store", lambda t: t[0] == "M" and t[3] == "10" and t[6] == "10",
         10, 16, "write data"),
    )
    with TemporaryDirectory() as d:
        tmp = Path(d)
        raw = tmp / "internal.log"
        for label, condition, col, base, reason in mutations:
            i = next(i for i, line in enumerate(lines) if condition(line.split()))
            row = lines[i].split()
            bits = row[col]
            fmt = "b" if base == 2 else "x"
            row[col] = format(int(bits, base) ^ 1, f"0{len(bits)}{fmt}")
            raw.write_text("".join(lines[:i]) + " ".join(row) + "\n" + "".join(lines[i+1:]))
            hits.append(reject(label, lambda: readback.internal(raw, commands), reason))

        data = (folder / "program.txt").read_bytes()
        (tmp / "program.txt").write_bytes(data + b"0\n")
        hits.append(reject("trailing program", lambda: readback.host(tmp, "B"), "host program"))
        (tmp / "program.txt").write_bytes(data)
        observed = (folder / "host.log").read_text().splitlines()
        target = next(i for i, row in enumerate(observed) if
                      row.startswith("0 ") and row.split()[5] == f"{jobs.Y:016x}" and
                      row.split()[7] == f"{jobs.memory(0)[1][jobs.Y]:016x}")
        row = observed[target].split()
        row[7] = f"{int(row[7], 16) ^ 1:016x}"
        (tmp / "host.log").write_text("\n".join(observed[:target] + [" ".join(row)] +
                                                 observed[target+1:]) + "\n")
        hits.append(reject("host result", lambda: readback.host(tmp, "B"), "wrong reply"))
    return hits


if __name__ == "__main__":
    sys.stdout.buffer.write(encode(controls(Path(sys.argv[1]))))
