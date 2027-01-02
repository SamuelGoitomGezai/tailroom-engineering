"""Fixed-rate application probes alongside background load. Local loopback only."""

import asyncio
import json
from pathlib import Path
from time import monotonic
import aiohttp
from serving.open_loop import local_api, schedule, replay
from serving.api import load, rank


# A probe occupies a real queue slot. Never retry a rejection.
async def measure(base, start):
    events = []
    async with aiohttp.ClientSession(
        base_url=base, timeout=aiohttp.ClientTimeout(total=1)
    ) as client:
        for i in range(500):
            due = start + i / 20
            await asyncio.sleep(max(0, due - monotonic()))
            t = monotonic()
            async with client.post(
                "/v1/recommend", json={"seen": [2, 10, 11]}, allow_redirects=False
            ) as r:
                data = await r.json()
                if r.status == 200:
                    if data.get("top10") != [19, 8, 17, 4, 3, 22, 23, 27, 30, 0]:
                        raise ValueError("Unexpected probe result")
                elif r.status != 429:
                    raise ValueError(r.status)
                events.append(
                    [
                        r.status,
                        round((t - due) * 1000, 3),
                        round((monotonic() - due) * 1000, 3),
                    ]
                )
    return events


def assess(events):
    if len(events) != 500:
        raise ValueError("Incomplete probe series")
    good = [c == 200 and ms <= 10 for c, _, ms in events]
    windows = [sum(good[i : i + 10]) for i in range(0, 500, 10)]
    # Last 3 seconds = 6 half-second windows. A later failure revokes recovery.
    confirmed = next(
        ((i + 3) * 0.5 for i in range(4) if min(windows[44 + i :]) == 10), None
    )
    return dict(
        on_time=[sum(good[:40]), sum(good[40:440]), sum(good[440:])],
        rejected=sum(c == 429 for c, _, _ in events),
        confirmation_s=confirmed,
        recovery_windows=windows[44:],
    )


async def trial(base, plan, expected):
    start = monotonic() + 0.5
    phases, events = await asyncio.gather(
        replay(base, plan, expected, start), measure(base, start)
    )
    if any(x["errors"] or x["dropped"] for x in phases.values()):
        raise RuntimeError("Invalid background traffic")
    return dict(background=phases, probes=events, summary=assess(events))


if __name__ == "__main__":
    weights = load("src/basket.bin")
    gaps = json.loads(Path("src/gaps.json").read_text())["ticks"]
    reports = []
    for seed in (107, 108, 109):
        plan = schedule(seed, gaps)
        expected = [
            r
            for i in range(0, len(plan), 64)
            for r in rank(weights, [v[2] for v in plan[i : i + 64]])
        ]
        with local_api() as base:
            outcome = asyncio.run(trial(base, plan, expected))
        reports.append(dict(seed=seed, **outcome))
        print(seed, outcome["summary"], flush=True)
    Path("local-probe.json").write_text(
        json.dumps(reports, separators=(",", ":")) + "\n"
    )
