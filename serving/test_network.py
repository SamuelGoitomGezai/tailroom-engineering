from time import monotonic

import pytest
from fastapi.testclient import TestClient

from serving.api import create_app
from serving.network_lab import GOLD, one, timings
from serving.network_report import (
    ARCHIVE,
    ORDER,
    read,
    report,
    stats,
    summarize,
    validate,
)


def test_lab_only_and_no_model_in_control():
    calls = []

    def predict(rows):
        calls.extend(rows)
        return [GOLD] * len(rows)

    body = {"seen": [2, 10, 11]}
    with TestClient(create_app(predict)) as c:
        assert c.post("/lab/control", json=body).status_code == 404
        assert "Server-Timing" not in c.post("/v1/recommend", json=body).headers
    calls.clear()
    with TestClient(create_app(predict, lab=True)) as c:
        assert c.post("/lab/control", json=body).json() == {"top10": GOLD}
        assert c.post("/lab/control", json={"seen": [2, 2]}).status_code == 422
        assert calls == []
        r = c.post("/v1/recommend", json=body)
        assert r.json() == {"top10": GOLD} and calls == [body["seen"]]
        assert timings(r.headers["Server-Timing"])["wait"] > 0


@pytest.mark.parametrize(
    "bad",
    [
        "wait;dur=nan, worker;dur=1",
        "wait;dur=1",
        "worker;dur=1, worker;dur=2",
        "wait;dur=-1, worker;dur=0",
    ],
)
def test_invalid_timing(bad):
    with pytest.raises(ValueError):
        timings(bad)


def test_keep_failures_in_denominator():
    rows = [
        {"status": s, "ms": ms, "lag": 0}
        for s, ms in [
            ("200", 100),
            ("429", 1),
            ("wrong", 2),
            ("timeout", 1000),
            ("200", 101),
        ]
    ]
    result = summarize(rows)
    assert result["scheduled"] == 5
    assert result["on_time"] == {"50": 0, "100": 1, "250": 2}
    assert result["client"]["median"] == 100.5
    assert stats([]) is None
    assert stats(range(1, 101))["p95"] == 95


@pytest.mark.asyncio
async def test_transport_timeout_and_misranking():
    class Client:
        status = 200

        def post(self, *args, **kw):
            assert not kw["allow_redirects"]
            return self

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

        async def json(self):
            if self.fail:
                raise TimeoutError()
            return {"top10": GOLD[::-1]}

    c = Client()
    for c.fail, expected in [(False, "wrong"), (True, "timeout")]:
        event = await one(c, monotonic() - 0.2, [2, 10, 11], GOLD, True)
        assert event["status"] == expected and event["lag"] >= 199


def test_recording_and_tamper_checks():
    runs = read(ARCHIVE)
    result = report(runs)
    for route in ("control", "model"):
        assert sum(r[route]["scheduled"] for r in result["individual"]) == 2400
        assert result["rrul-20"]["during"][route]["scheduled"] == 900
    with pytest.raises(ValueError, match="Incomplete"):
        validate(dict(runs[0], pairs=runs[0]["pairs"][:-1]), ORDER[0])
    with pytest.raises(ValueError, match="model"):
        validate(dict(runs[0], model="wrong"), ORDER[0])
    with pytest.raises(ValueError, match="clock"):
        validate(dict(runs[0], alignment_ms=51), ORDER[0])


def test_independent_scalar_reference():
    # Rebuild the ordered list directly from the binary with float32 rounding.
    # The service and client otherwise both use the same vectorized rank().
    from ctypes import c_float
    from pathlib import Path
    from struct import unpack_from

    from serving.network_lab import cases

    data = Path("src/basket.bin").read_bytes()
    scales = unpack_from("<1024f", data)
    quantized = memoryview(data)[4096:].cast("b")
    for row, expected in cases():
        scores = [0.0] * 1024
        for item in row:
            start = item * 1024
            for i, scale in enumerate(scales):
                weight = c_float(quantized[start + i] * scale).value
                scores[i] = c_float(scores[i] + weight).value
        unseen = (i for i in range(1024) if i not in row)
        assert sorted(unseen, key=lambda i: (-scores[i], i))[:10] == expected


def test_align_uses_only_local_clock_bracket():
    from serving.network_lab import align

    anchors = [(100.0, 1.0), (100.05, 1.05), (100.10, 1.10), (101.0, 1.15)]
    assert align(anchors, 100.075, 1.0) == pytest.approx((0.075, 0.0))
    with pytest.raises(ValueError, match="Unstable"):
        align(anchors, 100.12, 1.0)
    with pytest.raises(ValueError):
        align(anchors, 99, 1.0)


def test_published_deadline_comparison():
    runs = read(ARCHIVE)
    table = report(runs)
    for key, counts, p95, interior in (
        ("rrul-80", [48, 866, 882], 82.283, 644),
        ("rrul-20", [777, 784, 856], 248.925, 574),
    ):
        model = table[key]["during"]["model"]
        assert [model["on_time"][d] for d in ("50", "100", "250")] == counts
        assert model["client"]["p95"] == p95
        assert table[key]["interior"]["model"]["on_time"]["100"] == interior
        assert table[key]["after"]["model"]["on_time"]["100"] == 300
