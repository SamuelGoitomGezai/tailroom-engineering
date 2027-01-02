"""Bounded, local-only arrival replay. Run from the repository root on POSIX."""

import asyncio
import json
import os
import platform
import socket
import sys
from contextlib import contextmanager
from itertools import accumulate
from math import ceil
from pathlib import Path
from random import Random
from subprocess import Popen
from time import monotonic, sleep
from urllib.request import urlopen

import aiohttp

from serving.api import MODEL, load, rank

MAX_IN_FLIGHT = 128
PHASES = ("steady", "surge", "recovery")


def schedule(seed, gaps, surge_seconds=20):
    if (
        len(gaps) != 4800
        or gaps[0] != 0
        or any(type(v) is not int or v < 0 for v in gaps)
        or not sum(gaps)
    ):
        raise ValueError("Expected 4,800 chronological gaps")
    rng = Random(seed)
    result = []
    for phase, offset, span, count in zip(
        PHASES, (0, 2, 2 + surge_seconds), (2, surge_seconds, 3), (400, 4800, 600)
    ):
        # Fix the time axis before sending. No response is used to pace a later request.
        if phase == "surge":
            total = sum(gaps) + 1
            times = [v / total for v in accumulate(gaps)]
        else:
            times = sorted(rng.random() for _ in range(count))
        for t in times:
            ids = rng.sample(range(1024), rng.randint(1, 4))
            result.append((offset + span * t, phase, ids))
    return result


@contextmanager
def local_api():
    # Pass an already-bound ephemeral socket so we never drive an unrelated server.
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        base = f"http://127.0.0.1:{sock.getsockname()[1]}"
        env = dict(
            os.environ,
            QUEUE_CAPACITY="8",
            BATCH_SIZE="4",
            BATCH_WAIT_MS="2",
            TIMEOUT_MS="500",
        )
        proc = Popen(
            [
                sys.executable,
                "-m",
                "uvicorn",
                "serving.api:app",
                "--fd",
                str(sock.fileno()),
                "--no-access-log",
                "--log-level",
                "error",
            ],
            pass_fds=(sock.fileno(),),
            env=env,
        )
        try:
            for _ in range(100):
                if proc.poll() is not None:
                    raise RuntimeError("Service exited")
                sleep(0.05)
                try:
                    with urlopen(base + "/ready", timeout=0.5) as r:
                        if json.load(r)["model"] == MODEL:
                            break
                except OSError:
                    continue
            else:
                raise RuntimeError("Startup timeout")
            yield base
        finally:
            if proc.poll() is None:
                proc.terminate()
                proc.wait(timeout=10)


def p99(values):
    if not values:
        return None
    return round(sorted(values)[ceil(0.99 * len(values)) - 1] * 1000, 3)


def summarize(rows):
    report = {}
    for phase in PHASES:
        events = [r for r in rows if r[0] == phase]
        ok = [r for r in events if r[1] == 200]
        counts = {
            key: sum(r[1] == code for r in events)
            for key, code in (
                ("ok", 200),
                ("rejected", 429),
                ("dropped", 0),
                ("errors", -1),
            )
        }
        if sum(counts.values()) != len(events):
            raise ValueError("Unclassified response")
        report[phase] = dict(
            planned=len(events),
            **counts,
            within_10ms=sum(r[3] <= 0.010 for r in ok),
            launch_p99_ms=p99([r[2] for r in events if r[1] != 0]),
            scheduled_p99_ms=p99([r[3] for r in ok]),
            http_p99_ms=p99([r[3] - r[2] for r in ok]),
        )
    return report


async def replay(base, plan, expected, start=None):
    timeout = aiohttp.ClientTimeout(total=3)
    connector = aiohttp.TCPConnector(limit=MAX_IN_FLIGHT)
    async with aiohttp.ClientSession(
        base_url=base, connector=connector, timeout=timeout
    ) as client:

        async def send(phase, due, ids, answer):
            began = monotonic()
            code = -1
            try:
                async with client.post(
                    "/v1/recommend", json={"seen": ids}, allow_redirects=False
                ) as r:
                    payload = await r.json()
                    if r.status == 200 and payload.get("top10") == answer:
                        code = 200
                    elif r.status == 429 and r.headers.get("Retry-After") == "1":
                        code = 429
            except (aiohttp.ClientError, TimeoutError, ValueError):
                pass
            return phase, code, began - due, monotonic() - due

        for _ in range(12):
            if (await send("warm", monotonic(), plan[0][2], expected[0]))[1] != 200:
                raise RuntimeError("Warmup failed")
        rows, active = [], set()
        if start is None:
            start = monotonic() + 0.01
        elif monotonic() >= start:
            raise RuntimeError("Warmup overran the shared clock")
        for (offset, phase, ids), answer in zip(plan, expected, strict=True):
            due = start + offset
            if due > monotonic():
                await asyncio.sleep(max(0, due - monotonic()))
            finished = {task for task in active if task.done()}
            active -= finished
            rows.extend(task.result() for task in finished)
            if len(active) >= MAX_IN_FLIGHT:
                rows.append((phase, 0, None, None))
            else:
                active.add(asyncio.create_task(send(phase, due, ids, answer)))
        rows.extend(await asyncio.gather(*active))
        return summarize(rows)


def run(surge_seconds=20):
    weights = load("src/basket.bin")
    gaps = json.loads(Path("src/gaps.json").read_text())["ticks"]
    trials = []
    for seed in (107, 108, 109):
        plan = schedule(seed, gaps, surge_seconds)
        # Compute a per-request reference before starting the client's clock.
        expected = [
            answer
            for i in range(0, len(plan), 64)
            for answer in rank(weights, [r[2] for r in plan[i : i + 64]])
        ]
        with local_api() as base:
            result = asyncio.run(replay(base, plan, expected))
        trials.append(dict(seed=seed, phases=result))
        print(seed, result, flush=True)
    return dict(
        surge_seconds=surge_seconds,
        os=platform.system(),
        arch=platform.machine(),
        python=platform.python_version(),
        model=MODEL,
        max_in_flight=MAX_IN_FLIGHT,
        trials=trials,
    )


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("--seconds", choices=(2, 20, 60), type=int, default=20)
    report = run(parser.parse_args().seconds)
    Path("local-open.json").write_text(json.dumps(report, indent=2) + "\n")
    if any(
        p["errors"] or p["dropped"]
        for t in report["trials"]
        for p in t["phases"].values()
    ):
        raise SystemExit(
            "Incomplete delivery or response errors. Inspect local-open.json."
        )
