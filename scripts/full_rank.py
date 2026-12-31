"""Standalone CUDA experiment. Run in a fresh T4 session. No training data."""

import argparse
import hashlib
import json
import subprocess
import threading
import time
import urllib.request

import numpy as np
import torch

URL = "https://samuelgoitomgezai.github.io/tailroom-engineering/src/basket.bin"
DIGEST = "9838d2da7c126b45e1c1f93f283bdd958eef9238db710fee07c48b96a18a2548"


def sample_gpu(stop, readings):
    while not stop.is_set():
        raw = subprocess.check_output(
            [
                "nvidia-smi",
                "-i",
                "0",
                "--query-gpu=utilization.gpu",
                "--format=csv,noheader,nounits",
            ],
            timeout=5,
        )
        readings.append(int(raw.strip()))
        stop.wait(0.2)


def cases(seed, n, count):
    rng = np.random.default_rng(seed)
    x = np.full((count, 4), n, dtype=np.int64)
    for row in x:
        k = rng.integers(1, 5)
        row[:k] = rng.choice(n, k, replace=False)
    return x


def reference(w, x):
    answers = []
    for row in x:
        ids = row[row < len(w)]
        scores = w[ids].sum(0)
        scores[ids] = -np.inf
        answers.append(np.argsort(-scores, kind="stable")[:10])
    return np.array(answers)


@torch.inference_mode()
def rank(w, rows):
    ids = torch.from_numpy(rows).cuda()
    v = w[ids]
    # Keep the accumulation order identical to the CPU for close ties.
    out = ((v[:, 0] + v[:, 1]) + v[:, 2]) + v[:, 3]
    out.scatter_(1, ids, -torch.inf)
    return (
        torch.argsort(out[:, :-1], descending=True, stable=True)[:, :10]
        .contiguous()
        .cpu()
        .numpy()
    )


def tail_audit(base):
    """One T4 allocation, 24 distinct input blocks. Keep individual timings."""
    if "T4" not in torch.cuda.get_device_name():
        raise RuntimeError("This protocol requires a T4")
    gpu = torch.from_numpy(np.pad(base, ((0, 1), (0, 1)))).cuda()
    warm = cases(700, 1024, 32)
    for _ in range(100):
        rank(gpu, warm)
    result = dict(
        device=torch.cuda.get_device_name(),
        torch=str(torch.__version__),
        cuda=torch.version.cuda,
        digest=DIGEST,
        batch=32,
        blocks=[],
    )
    for seed in range(701, 725):
        rows = cases(seed, 1024, 512 * 32)
        truth = reference(base, rows)
        elapsed, answers = [], []
        for batch in rows.reshape(512, 32, 4):
            start = time.perf_counter_ns()
            answer = rank(gpu, batch)
            elapsed.append(time.perf_counter_ns() - start)
            answers.append(answer)
        np.testing.assert_array_equal(np.concatenate(answers), truth)
        result["blocks"].append(dict(seed=seed, ns=elapsed))
        print("Validated block", seed, flush=True)
    print("TAIL_AUDIT", json.dumps(result, separators=(",", ":")), flush=True)


def run(tail=False):
    if not torch.cuda.is_available():
        raise RuntimeError("CUDA required")
    raw = urllib.request.urlopen(URL, timeout=15).read()
    if hashlib.sha256(raw).hexdigest() != DIGEST:
        raise ValueError("model integrity")
    base = np.frombuffer(raw, "i1", offset=4096).reshape(1024, 1024) * np.frombuffer(
        raw, "<f4", 1024
    )
    if tail:
        return tail_audit(base)
    result = dict(
        device=torch.cuda.get_device_name(),
        torch=str(torch.__version__),
        cuda=torch.version.cuda,
        digest=DIGEST,
        trials=[],
    )
    for n in (1024, 8192):
        # The larger matrix tests scaling only. It has no relevance labels.
        w = (
            base
            if n == 1024
            else np.random.default_rng(61).standard_normal((n, n), dtype=np.float32)
        )
        gpu = torch.from_numpy(np.pad(w, ((0, 1), (0, 1)))).cuda()
        for trial, seed in enumerate([311, 622, 933]):
            rows = cases(seed, n, 1536)
            truth = reference(w, rows)
            sizes = [1, 8, 32]
            for b in sizes[trial:] + sizes[:trial]:
                for _ in range(20):
                    rank(gpu, rows[:b])
                torch.cuda.reset_peak_memory_stats()
                answers, ms = [], []
                for i in range(0, len(rows), b):
                    start = time.perf_counter_ns()
                    answers.append(rank(gpu, rows[i : i + b]))
                    ms.append((time.perf_counter_ns() - start) / 1e6)
                np.testing.assert_array_equal(np.concatenate(answers), truth)
                p50, p99 = np.percentile(ms, [50, 99])
                result["trials"].append(
                    dict(
                        n=n,
                        synthetic=n != 1024,
                        seed=seed,
                        batch=b,
                        requests=len(rows),
                        batches=len(ms),
                        p50=float(p50),
                        p99=float(p99),
                        rps=1000 * len(rows) / sum(ms),
                        peakBytes=torch.cuda.max_memory_allocated(),
                    )
                )
        if n == 8192:
            torch_gpu, sample_rows = gpu, rows[:32]
        del gpu
    # Sample utilization in a dedicated steady loop, away from timed trials.
    stop, readings = threading.Event(), []
    t = threading.Thread(target=sample_gpu, args=(stop, readings), daemon=True)
    t.start()
    until = time.monotonic() + 4
    try:
        while time.monotonic() < until:
            rank(torch_gpu, sample_rows)
    finally:
        stop.set()
        t.join()
    if not readings:
        raise RuntimeError("missing utilization samples")
    result["utilization8192Batch32"] = readings
    print("FULLTOPK_RESULT", json.dumps(result, separators=(",", ":")), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--tail", action="store_true")
    run(parser.parse_args().tail)
