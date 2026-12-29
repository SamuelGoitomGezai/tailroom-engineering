"""Closed-loop Locust experiment against a dedicated loopback instance only."""

from locust import HttpUser, task
from locust.env import Environment
import gevent
import json
from math import ceil
import sys
from pathlib import Path
from time import perf_counter


class Client(HttpUser):
    host = "http://127.0.0.1:18741"

    @task
    def recommend(self):
        return self.client.post("/v1/recommend", json={"seen": [2, 10, 11]}, timeout=3)


def exercise(clients, rounds, expected):
    durations = []
    rejected = errors = 0

    def requests(client):
        nonlocal errors, rejected
        for _ in range(rounds):
            start = perf_counter()
            response = client.recommend()
            elapsed = 1000 * (perf_counter() - start)
            if (
                response.status_code == 429
                and response.headers.get("Retry-After") == "1"
            ):
                rejected += 1
            elif response.status_code == 200 and response.json()["top10"] == expected:
                durations.append(elapsed)
            else:
                errors += 1

    start = perf_counter()
    gevent.joinall([gevent.spawn(requests, c) for c in clients], raise_error=True)
    elapsed = perf_counter() - start
    durations.sort()
    assert len(durations) + rejected + errors == len(clients) * rounds
    return dict(
        clients=len(clients),
        seconds=elapsed,
        ok=len(durations),
        rejected=rejected,
        errors=errors,
        acceptedRps=len(durations) / elapsed,
        **{
            f"p{p}": durations[ceil(p * len(durations) / 100) - 1]
            if durations
            else None
            for p in (50, 95, 99)
        },
    )


if __name__ == "__main__":
    env = Environment(user_classes=[Client])
    users = [Client(env) for _ in range(96)]
    expected = [19, 8, 17, 4, 3, 22, 23, 27, 30, 0]
    assert users[0].recommend().json()["top10"] == expected
    exercise(users[:4], 20, expected)
    report = {}
    for phase, concurrency, rounds in [
        ("steady", 4, 250),
        ("overload", 96, 60),
        ("recovery", 4, 250),
    ]:
        report[phase] = exercise(users[:concurrency], rounds, expected)
        print(phase, report[phase])
    assert not sum(x["errors"] for x in report.values())
    assert report["overload"]["rejected"] > 0
    assert report["steady"]["ok"] == report["recovery"]["ok"] == 1000
    if len(sys.argv) == 2:
        Path(sys.argv[1]).write_text(json.dumps(report, indent=2) + "\n")
