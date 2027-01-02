"""Join client and server observations by sample ID. No synchronized clocks."""

import gzip
import json
import sys
from math import ceil, isfinite
from pathlib import Path
from statistics import median

ARCHIVE = Path(__file__).resolve().parents[1] / "docs" / "tcp.json.gz"
DESIGN = (
    "idle80",
    "load20",
    "load80",
    "load80",
    "load20",
    "load20",
    "load80",
    "client_loss",
    "server_loss",
    "idle20",
)
N = 200


def number(x):
    return type(x) in (int, float) and isfinite(x) and x >= 0


def pack(folder):
    folder = Path(folder)
    server = {}
    for line in (folder / "server.jsonl").read_text().splitlines():
        token, delta = json.loads(line)
        if token in server:
            raise ValueError("Duplicate server ID")
        server[token] = delta
    runs = []
    for i in range(2 * len(DESIGN)):
        run = json.loads((folder / f"{i}.json").read_text())
        for row in run["records"]:
            row["rx"] = server.pop(row["id"])
        runs.append(run)
    if server:
        raise ValueError("Unmatched server events")
    validate(runs)
    return runs


def validate(runs):
    for i, (run, kind) in enumerate(zip(runs, DESIGN * 2, strict=True)):
        flows = run["flows"]
        if len(flows) != (8 if kind.startswith("load") else 0) or any(
            not number(v) or v == 0 for v in flows
        ):
            raise ValueError("Invalid background traffic")
        expected = {f"{i}-{j}-{arm}" for j in range(N) for arm in ("m", "c")}
        for row in run["records"]:
            key = row["id"]
            if key not in expected:
                raise ValueError("Unexpected or duplicate ID")
            expected.remove(key)
            if any(type(row[k]) is not int or row[k] < 0 for k in ("tx", "rx")):
                raise ValueError("Retransmission counters unavailable")
            if (
                not number(row["ms"])
                or not number(row["lag"])
                or row["lag"] > row["ms"]
            ):
                raise ValueError("Invalid client timing")
            if key.endswith("-m") and (
                not number(row["wait"])
                or not number(row["worker"])
                or row["wait"] + row["worker"] > row["ms"] - row["lag"] + 0.01
            ):
                raise ValueError("Invalid model timing")
        if expected:
            raise ValueError("Incomplete trial")


def load():
    with gzip.open(ARCHIVE, "rt") as f:
        runs = json.load(f)
    validate(runs)
    return runs


def describe(rows):
    times = sorted(x["ms"] for x in rows)
    return {
        "n": len(rows),
        "over_100": sum(t > 100 for t in times),
        "over_200": sum(t > 200 for t in times),
        "p50": round(median(times), 3) if times else None,
        "p95": times[ceil(0.95 * len(times)) - 1] if times else None,
        "request_retrans": sum(x["tx"] for x in rows),
        "response_retrans": sum(x["rx"] for x in rows),
    }


def summarize(rows):
    result = {"all": describe(rows)}
    for client, server, key in (
        (False, False, "neither"),
        (True, False, "client"),
        (False, True, "server"),
        (True, True, "both"),
    ):
        result[key] = describe(
            [x for x in rows if bool(x["tx"]) == client and bool(x["rx"]) == server]
        )
    return result


def report(runs):
    result = {}
    for offset, topology in ((0, "direct"), (10, "bridge")):
        result[topology] = {}
        for kind in dict.fromkeys(DESIGN):
            selected = [runs[offset + i] for i, k in enumerate(DESIGN) if k == kind]
            result[topology][kind] = {
                name: summarize(
                    [
                        x
                        for r in selected
                        for x in r["records"]
                        if x["id"].endswith(suffix)
                    ]
                )
                for name, suffix in (("model", "-m"), ("control", "-c"))
            }
    return result


if __name__ == "__main__":
    if len(sys.argv) > 1:
        print(json.dumps(pack(sys.argv[1]), separators=(",", ":"), allow_nan=False))
    else:
        print(json.dumps(report(load()), indent=2, allow_nan=False))
