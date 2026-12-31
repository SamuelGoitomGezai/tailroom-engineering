"""HTTP and RRUL measurements on a private veth pair inside one Linux VM."""

import asyncio
import gzip
import itertools
import json
import math
import sys
import tempfile
from datetime import datetime
from pathlib import Path
from random import Random
from time import monotonic, time

import aiohttp

from serving.api import MODEL, create_app, load, rank

BASE = "http://192.0.2.2:8000"
GOLD = [19, 8, 17, 4, 3, 22, 23, 27, 30, 0]
HZ = 20
WINDOW = 25
DEADLINE = 100
LAB = create_app(lab=True, capacity=64, batch=16, wait_ms=2, timeout_ms=150)


def cases():
    rng = Random(707)
    rows = [[2, 10, 11]] + [
        rng.sample(range(1024), rng.randint(1, 4)) for _ in range(599)
    ]
    weights = load("src/basket.bin")
    expected = [
        y for i in range(0, len(rows), 32) for y in rank(weights, rows[i : i + 32])
    ]
    if expected[0] != GOLD:
        raise ValueError("Model reference mismatch")
    return list(zip(rows, expected))


def timings(header):
    result = {}
    for part in header.split(","):
        key, raw = part.strip().split(";dur=")
        value = float(raw)
        if key in result or value < 0 or not math.isfinite(value):
            raise ValueError("Invalid timing")
        result[key] = value
    if result.keys() != {"wait", "worker"}:
        raise ValueError("Missing timing")
    return result


async def one(client, due, row, answer, model):
    start = monotonic()
    path = "/v1/recommend" if model else "/lab/control"
    result = {"lag": round((start - due) * 1000, 3)}
    try:
        async with client.post(path, json={"seen": row}, allow_redirects=False) as r:
            result["status"] = str(r.status)
            if r.status == 200:
                values = (await r.json())["top10"]
                if values != answer or not all(type(v) is int for v in values):
                    result["status"] = "wrong"
                elif model:
                    result.update(timings(r.headers["Server-Timing"]))
            else:
                await r.read()
    except TimeoutError:
        result["status"] = "timeout"
    except aiohttp.ClientError:
        result["status"] = "transport"
    except (ValueError, KeyError, TypeError):
        result["status"] = "invalid"
    result["ms"] = round((monotonic() - due) * 1000, 3)
    return result


def rrul(folder):
    (path,) = Path(folder).glob("*.flent.gz")
    with gzip.open(path, "rt") as f:
        raw = json.load(f)
    meta = raw["metadata"]
    if (meta["LENGTH"], meta["TOTAL_LENGTH"], meta["STEP_SIZE"]) != (15, 25, 0.2):
        raise ValueError("Unexpected RRUL schedule")
    t0 = datetime.fromisoformat(meta["T0"]).timestamp()
    series = meta["SERIES_META"]
    through = {}
    for direction in ("upload", "download"):
        flows = [f"TCP {direction} {name}" for name in ("BE", "BK", "CS5", "EF")]
        if any(series[k]["MEAN_VALUE"] <= 0 for k in flows):
            raise ValueError("Missing TCP flow")
        through[direction] = series[f"TCP {direction} sum"]["MEAN_VALUE"]
    ping = [[int(r["seq"]), r["val"]] for r in raw["raw_values"]["Ping (ms) ICMP"]]
    return t0, {"mbit_s": through, "ping": ping}


def align(anchors, t0, origin):
    ((a, b),) = [(a, b) for a, b in itertools.pairwise(anchors) if a[0] <= t0 < b[0]]
    first = a[1] - origin + (t0 - a[0])
    second = b[1] - origin + (t0 - b[0])
    mismatch = abs(first - second) * 1000
    if mismatch > 10 or b[1] - a[1] > 0.25:
        raise ValueError(f"Unstable T0 bracket ({mismatch:.3f} ms)")
    return (first + second) / 2, round(mismatch, 4)


async def trial(limit, stress):
    if limit not in (20, 80) or stress not in ("idle", "rrul"):
        raise ValueError("Unknown condition")
    plan = cases()

    def client():
        return aiohttp.ClientSession(
            base_url=BASE,
            timeout=aiohttp.ClientTimeout(total=1),
            connector=aiohttp.TCPConnector(limit=32),
        )

    with tempfile.TemporaryDirectory() as folder:
        async with client() as model, client() as control:
            async with model.get("/ready", allow_redirects=False) as r:
                if (await r.json()) != {"model": MODEL, "catalog": 1024}:
                    raise ValueError("Unexpected model")
            for session, real in ((model, True), (control, False)):
                if (await one(session, monotonic(), plan[0][0], GOLD, real))[
                    "status"
                ] != "200":
                    raise RuntimeError("Warmup failed")
            origin = monotonic()
            anchors = [(time(), origin)]
            if stress == "rrul":
                proc = await asyncio.create_subprocess_exec(
                    "flent",
                    "rrul",
                    "-H",
                    "192.0.2.2",
                    "-l",
                    "15",
                    "-f",
                    "summary",
                    "-o",
                    "report.txt",
                    cwd=folder,
                )
            tasks = []
            for i, (row, answer) in enumerate(plan):
                due = origin + i / HZ
                await asyncio.sleep(max(0, due - monotonic()))
                anchors.append((time(), monotonic()))
                calls = [
                    one(model, due, row, answer, True),
                    one(control, due, row, GOLD, False),
                ]
                if i % 2:
                    calls.reverse()
                tasks.append(asyncio.gather(*calls))
            replies = await asyncio.gather(*tasks)
            drift_ms = round(
                abs(time() - monotonic() - (anchors[0][0] - origin)) * 1000, 3
            )
            alignment_ms = 0.0
            if stress == "rrul":
                if await proc.wait():
                    raise RuntimeError("RRUL failed")
                t0, bg = rrul(folder)
                # Only T0 needs a wall-clock conversion. Use the local bracket,
                # not a possibly stale offset from either end of the run.
                start, alignment_ms = align(anchors, t0, origin)
            else:
                start, bg = 2.0, {}
    first = math.ceil(start * HZ)
    if first < 0 or first + WINDOW * HZ > len(plan):
        raise ValueError("Window outside probe coverage")
    pairs = []
    for i in range(first, first + WINDOW * HZ):
        items = replies[i][::-1] if i % 2 else replies[i]
        pairs.append({"model": items[0], "control": items[1]})
    return {
        "limit": limit,
        "mode": stress,
        "model": MODEL,
        "clock_shift_ms": drift_ms,
        "alignment_ms": alignment_ms,
        "first": first,
        "start_ms": round(start * 1000, 6),
        "background": bg,
        "pairs": pairs,
    }


if __name__ == "__main__":
    limit, mode, out = sys.argv[1:]
    record = asyncio.run(trial(int(limit), mode))
    with gzip.open(out, "xt") as f:
        json.dump(record, f, separators=(",", ":"), allow_nan=False)
    print(out, record["first"], record["background"].get("mbit_s"), flush=True)
