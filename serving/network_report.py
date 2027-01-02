"""Validate the recordings and count every scheduled request, including failures."""

import gzip
import json
import sys
from collections import Counter
from math import ceil, isfinite
from pathlib import Path
from statistics import median

from serving.network_lab import DEADLINE, HZ, MODEL, WINDOW

ORDER = [
    ("idle", 80),
    ("rrul", 80),
    ("rrul", 20),
    ("rrul", 20),
    ("rrul", 80),
    ("rrul", 80),
    ("rrul", 20),
    ("idle", 20),
]
PHASES = {"before": (0, 5), "during": (5, 20), "after": (20, 25)}
ARCHIVE = Path(__file__).resolve().parents[1] / "docs" / "network"


def number(v):
    return type(v) in (float, int) and isfinite(v) and v >= 0


def validate(run, condition):
    if (run["mode"], run["limit"]) != condition or run["model"] != MODEL:
        raise ValueError("Unexpected model or run order")
    if (
        not number(run["clock_shift_ms"])
        or not number(run["alignment_ms"])
        or run["alignment_ms"] > 10
    ):
        raise ValueError("Unstable clock")
    if (
        not 0 <= run["first"] <= 100
        or ceil(run["start_ms"] * HZ / 1000) != run["first"]
    ):
        raise ValueError("Invalid alignment")
    bg = run["background"]
    if run["mode"] == "rrul":
        for key in ("upload", "download"):
            rate = bg["mbit_s"][key]
            if not number(rate) or not 0 < rate <= 21:
                raise ValueError("Invalid throughput")
        seqs = set()
        for seq, rtt in bg["ping"]:
            if seq in seqs or seq not in range(125) or not number(rtt):
                raise ValueError("Invalid ping sequence")
            seqs.add(seq)
    elif bg:
        raise ValueError("Unexpected background traffic")
    if len(run["pairs"]) != HZ * WINDOW:
        raise ValueError("Incomplete window")
    for pair in run["pairs"]:
        for route in ("model", "control"):
            r = pair[route]
            if r["status"] not in {
                "invalid",
                "wrong",
                "transport",
                "timeout",
                "200",
                "429",
                "503",
                "504",
            }:
                raise ValueError("Unexpected outcome")
            if not number(r["lag"]) or not number(r["ms"]) or r["ms"] < r["lag"]:
                raise ValueError("Invalid client times")
            if (
                r["status"] == "200"
                and route == "model"
                and (
                    not number(r.get("wait"))
                    or not number(r.get("worker"))
                    or r["wait"] + r["worker"] > r["ms"] - r["lag"] + 0.01
                )
            ):
                raise ValueError("Invalid server times")


def read(folder):
    files = sorted(Path(folder).glob("*.json.gz"))
    if [p.name for p in files] != [f"{i}.json.gz" for i in range(len(ORDER))]:
        raise ValueError("Expected eight numbered recordings")
    runs = []
    for file, condition in zip(files, ORDER, strict=True):
        with gzip.open(file, "rt") as f:
            run = json.load(f)
        validate(run, condition)
        runs.append(run)
    return runs


def stats(values):
    if not values:
        return None
    v = sorted(values)
    return {
        "median": round(median(v), 3),
        **{f"p{p}": round(v[ceil(len(v) * p / 100) - 1], 3) for p in (95, 99)},
    }


def summarize(rows):
    ok = [r for r in rows if r["status"] == "200"]
    return {
        "scheduled": len(rows),
        "outcomes": dict(Counter(r["status"] for r in rows)),
        "on_time": {str(d): sum(r["ms"] <= d for r in ok) for d in (50, DEADLINE, 250)},
        "client": stats([r["ms"] for r in ok]),
        "lag": stats([r["lag"] for r in rows]),
        "wait": stats([r["wait"] for r in ok if "wait" in r]),
        "worker": stats([r["worker"] for r in ok if "worker" in r]),
    }


def section(runs, start, end):
    return {
        route: summarize(
            [
                pair[route]
                for run in runs
                for pair in run["pairs"][start * HZ : end * HZ]
            ]
        )
        for route in ("model", "control")
    }


def report(runs):
    result = {}
    for mode, limit in dict.fromkeys(ORDER):
        group = [r for r in runs if (r["mode"], r["limit"]) == (mode, limit)]
        result[f"{mode}-{limit}"] = {
            phase: section(group, *span) for phase, span in PHASES.items()
        }
        # Sensitivity check for the nominal phases, with edge seconds removed.
        result[f"{mode}-{limit}"]["interior"] = section(group, 7, 18)
    result["individual"] = [section([r], 5, 20) for r in runs]
    return result


if __name__ == "__main__":
    print(
        json.dumps(
            report(read(sys.argv[1] if len(sys.argv) > 1 else ARCHIVE)),
            indent=2,
            allow_nan=False,
        )
    )
