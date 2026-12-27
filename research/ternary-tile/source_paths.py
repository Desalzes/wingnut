"""Compare Yosys and nextpnr JSON across installation roots without dropping metadata."""

import hashlib
import json
from pathlib import Path

import collect
import flow


def fingerprint(data, suite):
    # These files carry the installation directory inside source locations.
    # Keep every byte except that literal directory, including source line numbers.
    directory = str(Path(suite).resolve())
    prefix = directory + "/lib/../share/yosys/"
    token = "@oss-cad-suite@/lib/../share/yosys/"
    count = data.count(prefix.encode())
    if not count or token.encode() in data:
        raise ValueError("Missing or ambiguous suite prefix")

    def occurrences(value, key=None):
        if type(value) is dict:
            return sum(occurrences(v, k) for k, v in value.items())
        if type(value) is list:
            return sum(occurrences(v, key) for v in value)
        if type(value) is str and key in ("src", "sources"):
            return value.count(prefix)
        return 0

    if occurrences(json.loads(data, object_pairs_hook=collect.unique)) != count:
        raise ValueError("Suite prefix outside source metadata")
    return {"locations": count,
            "sha256": hashlib.sha256(data.replace(prefix.encode(), token.encode())).hexdigest()}


def identities(physical):
    """Build the fixed file inventory from already validated corner identities."""
    checks = {}
    for row in physical["corners"]:
        name, seed = row["variant"], row["seed"]
        if name not in flow.VARIANTS or type(seed) is not int or seed not in range(1, 6):
            raise ValueError("Unregistered product path")
        k = name + "/mapped.json"
        value = row["synth_sha256"]["mapped.json"]
        if checks.setdefault(k, value) != value:
            raise ValueError("Mapped input changed between placements")
        for filename in ("routed.json", "report.json"):
            k = f"{name}/seed-{seed}/{filename}"
            if k in checks:
                raise ValueError("Duplicate placement")
            checks[k] = row["sha256"][filename]
    if len(checks) != 33:
        raise ValueError("Incomplete product inventory")
    return checks


def manifest(folder, suite, physical):
    result = {}
    for relative, digest in sorted(identities(physical).items()):
        data = (folder / relative).read_bytes()
        if hashlib.sha256(data).hexdigest() != digest:
            raise ValueError(f"File differs from its raw digest: {relative}")
        result[relative] = fingerprint(data, suite)
    return result
