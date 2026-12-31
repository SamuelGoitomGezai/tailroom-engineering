import json
from pathlib import Path

import pytest

from scripts import check_panels as panels


@pytest.mark.parametrize(
    "fault", ["empty", "nan", "zero", "missing", "wrong_model", None]
)
def test_panel_checks_reject_incomplete_runs(monkeypatch, fault):
    dashboard = json.loads(Path("ops/dashboards/serving.json").read_text())
    count = 0

    def fetch(url, data=None):
        nonlocal count
        if url.endswith("/ready"):
            return {
                "model": "" if fault == "wrong_model" else panels.DIGEST,
                "catalog": 1024,
            }
        if url.endswith("/v1/recommend"):
            count += 1
            return {"top10": [19, 8, 17, 4, 3, 22, 23, 27, 30, 0]}
        assert url.endswith("/api/dashboards/uid/tailroom")
        if fault == "missing":
            dashboard["panels"].pop()
        return {"dashboard": dashboard}

    def query(expr):
        if expr.startswith("tailroom_requests_total"):
            return [float(count)]
        if expr.startswith("tailroom_input_tv"):
            return [0.4, 0.2]
        if expr.startswith("histogram_quantile"):
            return {"empty": [], "nan": [float("nan")], "zero": [0]}.get(fault, [0.01])
        return [0] if expr == "tailroom_pending" else [1]

    monkeypatch.setattr(panels, "fetch", fetch)
    monkeypatch.setattr(panels, "query", query)
    monkeypatch.setattr(panels.time, "sleep", lambda value: None)
    if fault:
        with pytest.raises(ValueError):
            panels.verify()
    else:
        panels.verify()
        assert count == 512
