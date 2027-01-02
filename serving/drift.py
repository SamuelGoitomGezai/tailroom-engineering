"""Bounded input monitoring. Never retain identifiers, baskets or raw requests."""

from prometheus_client import Gauge, Counter

WINDOW = 256
LIMIT = 0.15
# Derived from UCI training baskets by scripts/drift_replay.py.
REFERENCE = ((1096, 688, 577, 11422), (6611, 10433, 19967, 12880))


def tv(a, b):
    """Total variation distance between histograms with identical bin boundaries."""
    sa, sb = sum(a), sum(b)
    if not sa or not sb or len(a) != len(b) or min(*a, *b) < 0:
        raise ValueError("Expected non-empty, aligned histograms")
    return sum(abs(x / sa - y / sb) for x, y in zip(a, b)) / 2


class Monitor:
    def __init__(self, registry, reference=REFERENCE):
        self.reference = reference
        self.hist = [[0] * 4, [0] * 4]
        self.streak = [0, 0]
        self.total = Counter(
            "tailroom_drift_windows", "Completed valid-input windows", registry=registry
        )
        self.distance = Gauge(
            "tailroom_input_tv",
            "Last completed window vs training",
            ["feature"],
            registry=registry,
        )
        self.alert = Gauge(
            "tailroom_input_alert",
            "Two consecutive shifts on the same feature",
            registry=registry,
        )
        self.since = Gauge(
            "tailroom_last_window_seconds",
            "Unix time of last completed window",
            registry=registry,
        )

    def observe(self, ids):
        # Called synchronously in the single ASGI event loop after validation, before admission.
        self.hist[0][len(ids) - 1] += 1
        for i in ids:
            self.hist[1][(i >= 32) + (i >= 128) + (i >= 512)] += 1
        if sum(self.hist[0]) < WINDOW:
            return None
        result = {}
        for k, name in enumerate(("size", "popularity")):
            value = tv(self.hist[k], self.reference[k])
            self.distance.labels(name).set(value)
            self.streak[k] = min(2, self.streak[k] + 1) if value > LIMIT else 0
            result[name] = round(value, 6)
        result["alert"] = max(self.streak) >= 2
        self.alert.set(int(result["alert"]))
        self.total.inc()
        self.since.set_to_current_time()
        self.hist = [[0] * 4, [0] * 4]
        return result
