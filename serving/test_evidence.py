import json
from pathlib import Path

import yaml
from promql_parser import parse

from serving.api import MODEL


def test_observability():
    services = yaml.safe_load(Path("compose.yaml").read_text())["services"]
    for service in services.values():
        assert service["ports"][0].startswith("127.0.0.1:")
    prom = yaml.safe_load(Path("ops/prometheus.yml").read_text())
    assert prom["scrape_configs"][0]["static_configs"][0]["targets"] == ["api:8000"]
    dashboard = json.loads(Path("ops/dashboards/serving.json").read_text())
    datasource = yaml.safe_load(
        Path("ops/provisioning/datasources/metrics.yml").read_text()
    )
    for panel in dashboard["panels"]:
        assert panel["datasource"]["uid"] == datasource["datasources"][0]["uid"]
        for target in panel["targets"]:
            parse(target["expr"])


def test_recorded_service():
    reports = json.loads(Path("src/service-run.json").read_text())
    assert len(reports) == 3
    for run in reports:
        for phase, r in run.items():
            assert r["errors"] == 0 and 0 < r["p50"] <= r["p95"] <= r["p99"]
            if phase == "overload":
                assert r["ok"] + r["rejected"] == 5760 and r["rejected"] > 0
            else:
                assert r["ok"] == 1000 and r["rejected"] == 0


def test_recorded_gpu():
    sessions = json.loads(Path("src/full-rank.json").read_text())
    assert len(sessions) == 2
    for session in sessions:
        assert "T4" in session["device"] and session["digest"] == MODEL
        assert len(session["trials"]) == 18
        assert len(session["utilization8192Batch32"]) > 3
        assert all(0 <= u <= 100 for u in session["utilization8192Batch32"])
        assert {(t["seed"], t["batch"], t["n"]) for t in session["trials"]} == {
            (s, b, n) for s in (311, 622, 933) for b in (1, 8, 32) for n in (1024, 8192)
        }
        for t in session["trials"]:
            assert t["requests"] == t["batch"] * t["batches"] == 1536
            assert t["synthetic"] == (t["n"] == 8192)
            assert 0 < t["p50"] <= t["p99"]
            assert t["peakBytes"] >= t["n"] ** 2 * 4 and t["rps"] > 0


def test_frozen_models():
    report = json.loads(Path("src/challengers.json").read_text())
    assert report["cases"] == 3129 and report["tailCases"] == 926
    assert report["models"]["EASE"][0]["hits"] == 750
    for name, runs in report["models"].items():
        if name != "EASE":
            assert [r["seed"] for r in runs] == [77, 83, 97]
            for r in runs:
                assert r["epoch"] == r["validation"].index(max(r["validation"])) + 1
                assert 0 <= r["tailHits"] <= r["hits"] <= report["cases"]
