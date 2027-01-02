"""Exercise the real Grafana datasource via loopback, using only Python's stdlib."""

import json
import math
from pathlib import Path
import time
from urllib.error import URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

API = "http://127.0.0.1:8000"
GRAFANA = "http://127.0.0.1:3000"
QUERY = GRAFANA + "/api/datasources/proxy/uid/tailroom/api/v1/query?"
DIGEST = "9838d2da7c126b45e1c1f93f283bdd958eef9238db710fee07c48b96a18a2548"


def fetch(url, data=None):
    req = Request(url, headers={"Content-Type": "application/json"})
    if data is not None:
        req.data = json.dumps(data).encode()
    with urlopen(req, timeout=4) as response:
        return json.load(response)


def wait_for(label, fn, seconds=90):
    end = time.monotonic() + seconds
    reason = "not ready"
    while time.monotonic() < end:
        try:
            result = fn()
            if result:
                return result
            reason = "no matching sample"
        except (URLError, TimeoutError, ConnectionError) as exc:
            reason = str(exc)
        time.sleep(1)
    raise RuntimeError(f"{label} failed: {reason}")


def recommend():
    actual = fetch(API + "/v1/recommend", {"seen": [2, 10, 11]})["top10"]
    if actual != [19, 8, 17, 4, 3, 22, 23, 27, 30, 0]:
        raise ValueError("Unexpected model output")


def query(expr):
    result = fetch(QUERY + urlencode({"query": expr}))
    if result["status"] != "success" or result["data"]["resultType"] != "vector":
        raise ValueError(f"Query failed: {expr}")
    return [float(row["value"][1]) for row in result["data"]["result"]]


def panel_values(dashboard):
    return {
        p["id"]: (p["datasource"]["uid"], p["targets"][0]["expr"])
        for p in dashboard["panels"]
    }


def verify():
    ready = wait_for("API", lambda: fetch(API + "/ready"))
    if ready["model"] != DIGEST or ready["catalog"] != 1024:
        raise ValueError("Unexpected model version")
    recorded = json.loads(Path("ops/dashboards/serving.json").read_text())
    live = wait_for(
        "Dashboard", lambda: fetch(GRAFANA + "/api/dashboards/uid/tailroom")
    )["dashboard"]
    panels = panel_values(live)
    if (
        len(live["panels"]) != 6
        or set(panels) != {1, 2, 3, 4, 5, 6}
        or panels != panel_values(recorded)
    ):
        raise ValueError("Provisioned dashboard differs from checked-in queries")
    recommend()
    counter = 'tailroom_requests_total{outcome="ok"}'
    start = wait_for("First scrape", lambda: query(counter))
    if len(start) != 1 or start[0] != 1:
        raise ValueError(f"Expected an isolated counter at 1. Got {start}")
    for _ in range(12):
        recommend()
        time.sleep(0.2)
    wait_for("Successful requests", lambda: query(counter) == [13.0], 15)
    # Two non-overlapping 256-request windows, all with exactly three IDs.
    for _ in range(512 - 13):
        recommend()
    wait_for("Drift alarm", lambda: query("tailroom_input_alert") == [1.0], 20)
    print("Verified 512 recommendations and a persistent input shift.")
    for key, (uid, expr) in sorted(panels.items()):
        values = query(expr)
        if (
            uid != "tailroom"
            or not values
            or not all(math.isfinite(v) and v >= 0 for v in values)
        ):
            raise ValueError(f"Panel {key} missing or invalid: {values}")
        if key == 5 and len(values) != 2:
            raise ValueError("Missing drift feature")
        if key != 3 and max(values) <= 0:
            raise ValueError(f"Panel {key} failed to observe the requests")
        print(f"Panel {key} verified: {values}")


if __name__ == "__main__":
    verify()
