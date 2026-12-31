"""Rebuild the training reference and audit temporal drift, without exporting IDs."""

from collections import Counter
import json
from pathlib import Path
from random import Random
from prometheus_client import CollectorRegistry
from serving.drift import Monitor, REFERENCE, WINDOW


def contexts(orders):
    counts = Counter(i for d, row in orders if d < "2011-10-01" for i in row)
    lookup = {
        i: k for k, i in enumerate(sorted(counts, key=lambda i: (-counts[i], i))[:1024])
    }
    rng = Random(471)
    train, later = [], []
    for day, row in orders:
        ids = [lookup[i] for i in row if i in lookup]
        if ids:
            dest = train if day < "2011-10-01" else later
            dest.append(rng.sample(ids, min(4, len(ids))))
    return train, later


def counts(rows):
    sizes, popularity = [0] * 4, [0] * 4
    for ids in rows:
        sizes[len(ids) - 1] += 1
        for i in ids:
            popularity[sum(i >= edge for edge in (32, 128, 512))] += 1
    return (tuple(sizes), tuple(popularity))


def replay(train, later):
    reference = counts(train)
    if reference != REFERENCE:
        raise ValueError(f"Review baseline change: {reference}")
    monitor = Monitor(CollectorRegistry())

    def feed(rows):
        return [v for r in rows if (v := monitor.observe(r))]

    complete = len(later) // WINDOW * WINDOW
    real = feed(later[:complete])
    control = Monitor(CollectorRegistry())
    scenario = train[: 2 * WINDOW] + [[1023]] * (2 * WINDOW) + train[: 2 * WINDOW]
    injected = [v for r in scenario if (v := control.observe(r))]
    return dict(
        reference=reference,
        train=len(train),
        later=len(later),
        partial=len(later) - complete,
        chronological=real,
        injection=injected,
    )


if __name__ == "__main__":
    import sys

    orders = json.loads(
        Path(sys.argv[1] if len(sys.argv) > 1 else "data/baskets.json").read_text()
    )["orders"]
    print(json.dumps(replay(*contexts(orders)), indent=2))
