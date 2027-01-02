import socket
import struct

import pytest

from scripts.tcp_report import load, report, summarize, validate
from serving.tcp_trial import tcp_info


def test_linux_counter_offsets(monkeypatch):
    monkeypatch.setattr(socket, "TCP_INFO", 11, raising=False)

    class Fixture:
        def getsockopt(self, level, key, size):
            assert (level, key, size) == (socket.IPPROTO_TCP, 11, 104)
            raw = bytearray(104)
            struct.pack_into("=I", raw, 24, 3)
            struct.pack_into(
                "=I", raw, 36, 999
            )  # currently retransmitted, not cumulative
            struct.pack_into("=I", raw, 100, 7)
            return raw

    assert tcp_info(Fixture()) == (3, 7)


def test_deadline_and_noncausal_counter():
    rows = [
        {"ms": 100, "tx": 0, "rx": 2},
        {"ms": 101, "tx": 0, "rx": 0},
        {"ms": 201, "tx": 1, "rx": 1},
    ]
    d = summarize(rows)
    assert d["all"]["over_100"] == 2
    assert d["server"]["over_100"] == 0
    assert d["neither"]["over_100"] == 1
    assert d["both"]["over_200"] == 1
    assert d["all"]["response_retrans"] == 3
    assert d["client"]["p95"] is None


def test_complete_paired_archive():
    data = load()
    for topology in report(data).values():
        for name in ("model", "control"):
            for condition in ("load20", "load80"):
                groups = topology[condition][name]
                assert groups["all"]["n"] == 600
                assert (
                    sum(groups[k]["n"] for k in ("neither", "client", "server", "both"))
                    == 600
                )
    row = data[0]["records"][0]
    row["rx"] = None
    with pytest.raises(ValueError, match="unavailable"):
        validate(data)
    row["rx"] = 0
    data[0]["records"].append(row)
    with pytest.raises(ValueError, match="duplicate"):
        validate(data)
    data[0]["records"].pop()
    data[0]["records"].pop()
    with pytest.raises(ValueError, match="Incomplete"):
        validate(data)


def test_queue_placement_and_loss_controls():
    results = report(load())
    for name, late, unexplained, loss in [
        ("direct", [71, 18], [38, 10], [13, 13]),
        ("bridge", [111, 16], [0, 0], [14, 15]),
    ]:
        experiment = results[name]
        for i, limit in enumerate(("20", "80")):
            loaded = experiment["load" + limit]["model"]
            assert loaded["all"]["over_100"] == late[i]
            assert loaded["neither"]["over_100"] == unexplained[i]
            assert experiment["idle" + limit]["model"]["all"]["over_100"] == 0
        for i, side in enumerate(("client", "server")):
            injected = experiment[side + "_loss"]["model"]
            assert injected["all"]["over_100"] == loss[i]
            assert injected["neither"]["over_100"] == 0
