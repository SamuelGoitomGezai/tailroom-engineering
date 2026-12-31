"""Single-worker inference. Each process has its own bounded queue and registry."""

import asyncio
import hashlib
import os
from contextlib import asynccontextmanager
from pathlib import Path

from serving.drift import Monitor

import numpy as np
from fastapi import FastAPI, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field, StrictInt, field_validator
from prometheus_client import (
    CollectorRegistry,
    Counter,
    Gauge,
    Histogram,
    generate_latest,
    CONTENT_TYPE_LATEST,
)

N = 1024
MODEL = "9838d2da7c126b45e1c1f93f283bdd958eef9238db710fee07c48b96a18a2548"


def load(path):
    blob = Path(path).read_bytes()
    if hashlib.sha256(blob).hexdigest() != MODEL:
        raise ValueError("Unexpected EASE model digest")
    weights = np.frombuffer(blob, "i1", offset=N * 4).reshape(N, N) * np.frombuffer(
        blob, "<f4", N
    )
    return np.vstack([weights, np.zeros((1, N), dtype="f4")])


def rank(weights, rows):
    ids = np.array([row + [N] * (4 - len(row)) for row in rows])
    scores = weights[ids].sum(axis=1)
    for values, seen in zip(scores, rows):
        values[seen] = -np.inf
    return np.argsort(-scores, axis=1, kind="stable")[:, :10].tolist()


class Query(BaseModel):
    model_config = ConfigDict(extra="forbid")
    seen: list[StrictInt] = Field(min_length=1, max_length=4)

    @field_validator("seen")
    @classmethod
    def unique_ids(cls, ids):
        if len(set(ids)) != len(ids) or not all(0 <= i < N for i in ids):
            raise ValueError("Provide distinct catalog IDs from 0 to 1023")
        return ids


class Batcher:
    def __init__(self, predict, capacity=64, batch=16, wait_ms=2, timeout_ms=150):
        if min(capacity, batch, timeout_ms) <= 0 or not 0 <= wait_ms < timeout_ms:
            raise ValueError("Invalid serving limits")
        self.queue = asyncio.Queue(maxsize=capacity)
        self.predict, self.batch = predict, batch
        self.wait, self.timeout = wait_ms / 1000, timeout_ms / 1000
        self.worker = None
        self.registry = reg = CollectorRegistry()
        self.drift = Monitor(reg)
        self.depth = Gauge("tailroom_pending", "Requests waiting", registry=reg)
        self.count = Counter(
            "tailroom_requests", "Validated requests", ["outcome"], registry=reg
        )
        self.sizes = Histogram(
            "tailroom_batch",
            "Scored batch size",
            buckets=[1, 2, 4, 8, 16, 32, 64],
            registry=reg,
        )
        self.time = Histogram(
            "tailroom_seconds",
            "Successful enqueue to completion",
            buckets=[0.001, 0.002, 0.004, 0.008, 0.016, 0.032, 0.064, 0.128, 0.256, 1],
            registry=reg,
        )

    def ready(self):
        return self.worker is not None and not self.worker.done()

    async def submit(self, row):
        loop = asyncio.get_running_loop()
        start = loop.time()
        future = loop.create_future()
        outcome = "unavailable"
        try:
            if not self.ready():
                raise HTTPException(503, "Worker unavailable")
            try:
                self.queue.put_nowait((row, future))
            except asyncio.QueueFull:
                outcome = "overload"
                raise HTTPException(429, "Queue full", headers={"Retry-After": "1"})
            self.depth.set(self.queue.qsize())
            try:
                answer = await asyncio.wait_for(future, self.timeout)
            except TimeoutError:
                outcome = "expired"
                raise HTTPException(504, "Request deadline exceeded")
            if answer is None:
                raise HTTPException(503, "Inference unavailable")
            outcome = "ok"
            self.time.observe(loop.time() - start)
            return answer
        except asyncio.CancelledError:
            outcome = "cancelled"
            raise
        finally:
            future.cancel()
            self.count.labels(outcome).inc()

    async def run(self):
        loop = asyncio.get_running_loop()
        while True:
            group = [await self.queue.get()]
            try:
                end = loop.time() + self.wait
                while len(group) < self.batch:
                    if not self.queue.empty():
                        group.append(self.queue.get_nowait())
                    elif loop.time() < end:
                        try:
                            async with asyncio.timeout_at(end):
                                group.append(await self.queue.get())
                        except TimeoutError:
                            break
                    else:
                        break
                self.depth.set(self.queue.qsize())
                active = [(row, f) for row, f in group if not f.done()]
                if active:
                    self.sizes.observe(len(active))
                    try:
                        outputs = await asyncio.to_thread(
                            self.predict, [r for r, _ in active]
                        )
                        if len(outputs) != len(active):
                            raise ValueError("Batch size mismatch")
                    except Exception:
                        outputs = [None] * len(active)
                    for (_, future), result in zip(active, outputs):
                        if not future.done():
                            future.set_result(result)
            finally:
                for _, future in group:
                    if not future.done():
                        future.set_result(None)
                    self.queue.task_done()

    async def close(self):
        worker, self.worker = self.worker, None
        worker.cancel()
        await asyncio.gather(worker, return_exceptions=True)
        while not self.queue.empty():
            _, future = self.queue.get_nowait()
            if not future.done():
                future.set_result(None)
            self.queue.task_done()
        self.depth.set(0)


def create_app(predict=None, **settings):
    @asynccontextmanager
    async def lifespan(app):
        fn = predict
        if fn is None:
            weights = load(os.getenv("MODEL_PATH", "src/basket.bin"))

            def fn(rows):
                return rank(weights, rows)

        service = Batcher(fn, **settings)
        app.state.service = service
        service.worker = asyncio.create_task(service.run())
        try:
            yield
        finally:
            await service.close()

    app = FastAPI(title="Tailroom", lifespan=lifespan)

    @app.get("/health")
    async def health():
        return {"live": True}

    @app.get("/ready")
    async def ready():
        if not app.state.service.ready():
            raise HTTPException(503, "Worker unavailable")
        return {"model": MODEL, "catalog": N}

    @app.get("/metrics")
    async def metrics():
        return Response(
            generate_latest(app.state.service.registry), media_type=CONTENT_TYPE_LATEST
        )

    @app.post("/v1/recommend")
    async def recommend(query: Query):
        app.state.service.drift.observe(query.seen)
        return {"top10": await app.state.service.submit(query.seen)}

    return app


app = create_app(
    capacity=int(os.getenv("QUEUE_CAPACITY", "64")),
    batch=int(os.getenv("BATCH_SIZE", "16")),
    wait_ms=int(os.getenv("BATCH_WAIT_MS", "2")),
    timeout_ms=int(os.getenv("TIMEOUT_MS", "150")),
)
