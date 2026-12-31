"""Delayed-label audit. Regenerate from the same UCI baskets as challengers.py."""

from collections import Counter
import json
from math import sqrt
from pathlib import Path
import sys

import numpy as np
from serving.api import load, rank


def interval(hits, n):
    if not 0 <= hits <= n or not n:
        raise ValueError("Expected hits and a positive denominator")
    p, z = hits / n, 1.96
    r = z * sqrt((p * (1 - p) + z * z / (4 * n)) / n)
    return [
        round((p + z * z / (2 * n) + sign * r) / (1 + z * z / n), 6) for sign in (-1, 1)
    ]


def audit(orders):
    train = Counter(k for day, b in orders if day < "2011-10-01" for k in b)
    catalog = {
        k: i for i, k in enumerate(sorted(train, key=lambda k: (-train[k], k))[:1024])
    }
    weights = load("src/basket.bin")
    report = {}
    for month, seed in (("2011-10", 613), ("2011-11", 614), ("2011-12", None)):
        # Continue November's RNG into December, matching the pinned test mask.
        if seed is not None:
            rng = np.random.default_rng(seed)
        baskets = [b for day, b in orders if day.startswith(month)]
        xs, ys = [], []
        for b in baskets:
            ids = [catalog[k] for k in b if k in catalog]
            if len(ids) >= 2:
                rng.shuffle(ids)
                xs.append(ids[1:5])
                ys.append(ids[0])
        predictions = [
            r for i in range(0, len(xs), 64) for r in rank(weights, xs[i : i + 64])
        ]
        hits = sum(label in row for label, row in zip(ys, predictions, strict=True))
        report[month] = dict(
            baskets=len(baskets),
            eligible=len(xs),
            hits=hits,
            hit10=round(hits / len(xs), 6),
            wilson95=interval(hits, len(xs)),
            outside=sum(k not in catalog for b in baskets for k in b),
            item_count=sum(map(len, baskets)),
        )
    return report


if __name__ == "__main__":
    path = Path(sys.argv[1] if len(sys.argv) > 1 else "data/baskets.json")
    print(json.dumps(audit(json.loads(path.read_text())["orders"]), indent=2))
