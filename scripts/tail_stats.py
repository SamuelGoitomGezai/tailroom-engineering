"""Within-session uncertainty for pooled, preformed batch latency."""

from pathlib import Path
import json
import numpy as np


def summarize(record):
    if record["batch"] != 32 or [b["seed"] for b in record["blocks"]] != list(
        range(701, 725)
    ):
        raise ValueError("Unexpected block design")
    ns = np.asarray([b["ns"] for b in record["blocks"]])
    if ns.shape != (24, 512) or ns.dtype.kind not in "iu" or (ns <= 0).any():
        raise ValueError("Missing or invalid timings")
    rng = np.random.default_rng(471)
    # Resample whole contiguous blocks, keeping nearby measurements together.
    estimates = []
    for _ in range(2000):
        draw = ns[rng.integers(0, len(ns), len(ns))]
        estimates.append(np.percentile(draw, 99))

    def ms(n):
        return round(float(n) / 1e6, 6)

    return dict(
        batches=ns.size,
        lists=ns.size * 32,
        p50_ms=ms(np.median(ns)),
        p99_ms=ms(np.percentile(ns, 99)),
        ci95_ms=list(map(ms, np.percentile(estimates, [2.5, 97.5]))),
        block_p99_ms=list(map(ms, np.percentile(ns, 99, axis=1))),
    )


if __name__ == "__main__":
    print(
        json.dumps(
            summarize(json.loads(Path("src/t4-tail.json").read_text())), indent=2
        )
    )
