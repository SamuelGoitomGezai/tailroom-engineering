import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from prometheus_client import CollectorRegistry

from scripts.tail_stats import summarize as stats
from serving.api import create_app, MODEL
from serving.drift import Monitor, REFERENCE, tv, WINDOW
from serving.open_loop import schedule, summarize, p99


def saved(name):
    return json.loads(Path(f"src/{name}.json").read_text())


def test_nonoverlapping_windows_and_recovery():
    registry = CollectorRegistry()
    monitor = Monitor(registry)
    assert registry.get_sample_value("tailroom_drift_windows_total") == 0
    for _ in range(WINDOW - 1):
        assert monitor.observe([1023]) is None
    assert not monitor.observe([1023])["alert"]
    for _ in range(WINDOW):
        result = monitor.observe([1023])
    assert result["alert"]
    assert registry.get_sample_value("tailroom_input_alert") == 1
    assert registry.get_sample_value("tailroom_drift_windows_total") == 2
    assert monitor.hist == [[0] * 4, [0] * 4]
    # A complete normal window clears an alert.
    m = Monitor(CollectorRegistry(), ((1, 0, 0, 0), (1, 0, 0, 0)))
    for _ in range(2 * WINDOW):
        result = m.observe([512])
    assert result["alert"]
    for _ in range(WINDOW):
        result = m.observe([0])
    assert result == dict(alert=False, size=0, popularity=0)


def test_different_features_do_not_combine():
    m = Monitor(CollectorRegistry(), ((1, 0, 0, 0), (1, 0, 0, 0)))
    for row in ([1, 2], [990]):
        for _ in range(WINDOW):
            result = m.observe(row)
        assert not result["alert"]


def test_tv():
    assert tv((1, 0), (0, 1)) == 1 and tv((2, 4), (3, 6)) == 0
    assert tv((85, 15), (100, 0)) == pytest.approx(0.15)
    for invalid in ((1,), (0, 0), (1, -1)):
        with pytest.raises(ValueError):
            tv((1, 0), invalid)


def test_http_input_without_identifiers():
    with TestClient(create_app(lambda rows: [[1]] * len(rows))) as c:
        assert c.post("/v1/recommend", json={"seen": [1024]}).status_code == 422
        for _ in range(WINDOW - 1):
            assert c.post("/v1/recommend", json={"seen": [2]}).status_code == 200
        assert "tailroom_input_tv{" not in c.get("/metrics").text
        c.post("/v1/recommend", json={"seen": [2]})
        data = c.get("/metrics").text
        assert data.count("tailroom_input_tv{feature=") == 2
        assert "tailroom_drift_windows_total 1.0" in data


def test_trace_clock_and_payloads():
    gaps = saved("gaps")["ticks"]
    replay = schedule(107, gaps)
    assert replay == schedule(107, gaps)
    assert len(replay) == 5800
    times = [t for t, _, _ in replay]
    assert (
        sorted(times) == times and times[400] == 2 and times[5199] < 22 <= times[5200]
    )
    assert all(len(set(row)) == len(row) and 1 <= len(row) <= 4 for _, _, row in replay)
    assert {phase for _, phase, _ in replay} == {"steady", "surge", "recovery"}
    with pytest.raises(ValueError):
        schedule(42, [-1] * 4800)


def test_rejections_and_dropped_requests_are_not_successes():
    rows = [
        ("surge", 200, 0.003, 0.012),
        ("surge", 429, 0, 0.002),
        ("surge", 0, None, None),
        ("surge", -1, 0, 0.1),
    ]
    out = summarize(rows)
    assert out["surge"] == dict(
        planned=4,
        ok=1,
        rejected=1,
        dropped=1,
        errors=1,
        within_10ms=0,
        launch_p99_ms=3,
        scheduled_p99_ms=12,
        http_p99_ms=9,
    )
    assert out["steady"]["http_p99_ms"] is None
    assert p99([0.001] * 99 + [2]) == 1


def test_real_recordings():
    for name in ("open-pilot", "open-run", "open-control"):
        report = saved(name)
        assert report["model"] == MODEL
        assert [r["seed"] for r in report["trials"]] == [107, 108, 109]
        for run in report["trials"]:
            for key, n in [("steady", 400), ("surge", 4800), ("recovery", 600)]:
                p = run["phases"][key]
                assert (
                    n
                    == p["planned"]
                    == sum(p[k] for k in ("ok", "rejected", "errors", "dropped"))
                )
                assert 0 <= p["within_10ms"] <= p["ok"]
                if name != "open-pilot":
                    assert p["errors"] == p["dropped"] == 0
    d = saved("drift")
    assert d["reference"] == list(map(list, REFERENCE))
    assert len(d["chronological"]) * WINDOW + d["partial"] == d["later"]
    assert [r["alert"] for r in d["injection"]] == [
        False,
        False,
        False,
        True,
        False,
        False,
    ]


def test_recompute_uncertainty():
    x = saved("t4-tail")
    assert "T4" in x["device"] and x["digest"] == MODEL
    assert stats(x) == saved("t4-stats")
    x["blocks"][0]["ns"][0] = -1
    with pytest.raises(ValueError):
        stats(x)
    x["blocks"].pop()
    with pytest.raises(ValueError):
        stats(x)


def test_delayed_quality_agrees_with_frozen_evaluation():
    from scripts.quality import interval

    d = saved("quality")
    valid, nov, dec = d.values()
    assert sum(r["hits"] for r in (nov, dec)) == 750
    assert sum(r["eligible"] for r in (nov, dec)) == 3129
    assert sum(r["baskets"] for r in (nov, dec)) == 3567
    for m in (valid, nov, dec):
        assert interval(m["hits"], m["eligible"]) == m["wilson95"]
        assert m["wilson95"][0] < m["hit10"] < m["wilson95"][1]
        assert m["outside"] <= m["item_count"]
    assert interval(0, 10)[0] == 0 and interval(10, 10)[1] == 1
    with pytest.raises(ValueError):
        interval(0, 0)


def test_probe_confirmation_and_late_relapse():
    from serving.probe import assess

    good = [(200, 1, 4)] * 500
    assert assess(good)["confirmation_s"] == 1.5
    good[440] = (429, 0, 1)
    assert assess(good)["confirmation_s"] == 2
    good[-1] = (200, 5, 11)
    assert assess(good)["confirmation_s"] is None
    with pytest.raises(ValueError):
        assess(good[:-1])
    reports = saved("probe")
    assert [t["seed"] for t in reports] == [107, 108, 109]
    for t in reports:
        assert assess(t["probes"]) == t["summary"]
        assert all(p["errors"] + p["dropped"] == 0 for p in t["background"].values())
    assert [sum(r["summary"]["on_time"][i] for r in reports) for i in range(3)] == [
        120,
        1193,
        180,
    ]


def test_reported_totals():
    for name, seconds, totals in [
        ("open-pilot", 2, [1981, 8633, 3786, 2727]),
        ("open-run", 20, [0, 573, 13827, 13626]),
        ("open-control", 60, [0, 88, 14312, 14122]),
    ]:
        d = saved(name)
        assert d["surge_seconds"] == seconds
        assert [
            sum(t["phases"]["surge"][k] for t in d["trials"])
            for k in ("dropped", "rejected", "ok", "within_10ms")
        ] == totals
