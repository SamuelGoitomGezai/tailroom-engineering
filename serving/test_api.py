import asyncio
import threading

import numpy as np
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from serving.api import Batcher, create_app, load, rank


def test_model_and_validation():
    weights = load("src/basket.bin")
    rows = [[0], [2, 10, 11], [99, 88, 77, 66]]
    with TestClient(create_app()) as client:
        assert client.get("/health").json()["live"]
        assert client.get("/ready").json()["catalog"] == 1024
        expected = rank(weights, rows)
        assert expected[0] == [90, 154, 3, 40, 21, 11, 5, 45, 148, 53]
        for row, answer in zip(rows, expected):
            assert (
                client.post("/v1/recommend", json={"seen": row}).json()["top10"]
                == answer
            )
            assert not set(answer).intersection(row)
            assert len(set(answer)) == 10
        for ids in [[], [1, 1], [True], [0.1], ["1"], [-1], [1024], list(range(5))]:
            assert client.post("/v1/recommend", json={"seen": ids}).status_code == 422
        metrics = client.get("/metrics").text
        assert 'tailroom_requests_total{outcome="ok"} 3.0' in metrics
        assert "tailroom_seconds_count 3.0" in metrics


def test_integrity(tmp_path):
    path = tmp_path / "broken"
    path.write_bytes(b"wrong")
    with pytest.raises(ValueError):
        load(path)
    with pytest.raises(ValueError):
        Batcher(None, capacity=0)
    assert rank(np.zeros((1025, 1024)), [[1]]) == [[0, 2, 3, 4, 5, 6, 7, 8, 9, 10]]


@pytest.mark.asyncio
async def test_batch_order_and_failure_recovery():
    calls = []

    def score(rows):
        calls.append(rows)
        if len(calls) == 1:
            raise ValueError("predict failed")
        return rows

    b = Batcher(score, batch=3, wait_ms=50, timeout_ms=2000)
    b.worker = asyncio.create_task(b.run())
    try:
        for i in range(2):
            result = await asyncio.gather(
                *(b.submit([j]) for j in range(3)), return_exceptions=True
            )
            if i == 0:
                assert [e.status_code for e in result] == [503] * 3
            else:
                assert result == [[0], [1], [2]]
        assert list(map(len, calls)) == [3, 3]
    finally:
        await b.close()


@pytest.mark.asyncio
async def test_backpressure_cancel_shutdown():
    entered, release = threading.Event(), threading.Event()

    def slow(rows):
        entered.set()
        release.wait(3)
        return rows

    b = Batcher(slow, capacity=1, batch=1, timeout_ms=3000)
    b.worker = asyncio.create_task(b.run())
    running = asyncio.create_task(b.submit([3]))
    try:
        assert await asyncio.to_thread(entered.wait, 2)
        cancelled = asyncio.create_task(b.submit([1]))
        await asyncio.sleep(0)
        with pytest.raises(HTTPException) as err:
            await b.submit([4])
        assert err.value.status_code == 429 and err.value.headers["Retry-After"] == "1"
        cancelled.cancel()
        await asyncio.gather(cancelled, return_exceptions=True)
    finally:
        await b.close()
        release.set()
    with pytest.raises(HTTPException) as err:
        await running
    assert err.value.status_code == 503
    assert not b.ready() and b.queue.empty()


@pytest.mark.asyncio
async def test_deadline_and_recovery():
    release = threading.Event()

    def slow(rows):
        release.wait(1)
        return rows

    b = Batcher(slow, batch=1, timeout_ms=30)
    b.worker = asyncio.create_task(b.run())
    try:
        with pytest.raises(HTTPException) as error:
            await b.submit([1])
        assert error.value.status_code == 504
        release.set()
        await b.queue.join()
        b.timeout = 1
        assert await b.submit([3]) == [3]
    finally:
        release.set()
        await b.close()
