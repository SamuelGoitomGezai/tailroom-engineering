"""Fixed-budget CPU comparison. Run from project root after scripts/train.py."""

import hashlib
import json
from collections import Counter
from pathlib import Path
from time import perf_counter_ns

import numpy as np
import torch
from torch import nn

torch.set_num_threads(2)
torch.use_deterministic_algorithms(True)
orders = json.loads(Path("data/baskets.json").read_text())["orders"]
train = [b for day, b in orders if day < "2011-10-01"]
counts = Counter(x for b in train for x in b)
lookup = {
    x: i for i, x in enumerate(sorted(counts, key=lambda x: (-counts[x], x))[:1024])
}
N = len(lookup)


def encoded(b):
    return [lookup[k] for k in b if k in lookup]


def masks(rows, rng):
    xs, ys = [], []
    for tokens in rows:
        if len(tokens) >= 2:
            ids = tokens.copy()
            rng.shuffle(ids)
            xs.append(ids[1:5])
            ys.append(ids[0])
    return xs, ys


def pack(xs):
    return torch.tensor([x + [N] * (4 - len(x)) for x in xs])


class Retriever(nn.Module):
    def __init__(self, nonlinear):
        super().__init__()
        self.context = nn.Embedding(N + 1, 64, padding_idx=N)
        self.project = (
            nn.Sequential(nn.Linear(64, 128), nn.GELU(), nn.Linear(128, 64))
            if nonlinear
            else nn.Linear(64, 64)
        )
        self.items = nn.Embedding(N, 64)

    def forward(self, x):
        query = self.context(x).sum(1) / (x != N).sum(1, keepdim=True)
        return self.project(query) @ self.items.weight.T


@torch.inference_mode()
def score(net, xs, ys):
    def infer(rows):
        values = net(pack(rows)).numpy()
        for v, row in zip(values, rows):
            v[row] = -np.inf
        return np.argsort(-values, axis=1, kind="stable")[:, :10]

    top = np.vstack([infer(xs[i : i + 128]) for i in range(0, len(xs), 128)])
    hits = top == np.asarray(ys)[:, None]
    return hits.any(1), hits @ (1 / np.log2(np.arange(2, 12)))


def fit(nonlinear, seed, training, validation, extended):
    torch.manual_seed(seed)
    model = Retriever(nonlinear)
    if extended:
        nn.init.normal_(model.items.weight, std=0.08)
    opt = torch.optim.AdamW(model.parameters(), lr=0.005)
    rng = np.random.default_rng(seed)
    history, best = [], None
    for epoch in range(12):
        xs, ys = masks(training * (5 if extended else 1), rng)
        x, y = pack(xs), torch.tensor(ys)
        for idx in torch.randperm(len(y)).split(256):
            loss = nn.functional.cross_entropy(model(x[idx]), y[idx])
            opt.zero_grad()
            loss.backward()
            opt.step()
        ndcg = float(score(model, *validation)[1].mean())
        if not history or ndcg > max(history):
            best = {k: v.detach().clone() for k, v in model.state_dict().items()}
        history.append(ndcg)
    model.load_state_dict(best)
    return model.eval(), dict(
        seed=seed, epoch=int(np.argmax(history)) + 1, validation=history
    )


def evaluate(net, xs, ys, ease=False):
    hits, gain = score(net, xs, ys)
    tail = np.array(ys) >= N // 2
    times = []
    with torch.inference_mode():
        for row in xs[:550]:
            start = perf_counter_ns()
            result = net(pack([row])).numpy()[0]
            result[row] = -np.inf
            np.argsort(-result, kind="stable")[:10]
            times.append((perf_counter_ns() - start) / 1000)
    return dict(
        hits=int(hits.sum()),
        tailHits=int(hits[tail].sum()),
        ndcg=float(gain.mean()),
        weightBytes=4 * N * N
        if ease
        else sum(p.numel() * p.element_size() for p in net.parameters()),
        p50us=float(np.median(times[50:])),
        p95us=float(np.percentile(times[50:], 95)),
    )


training = [encoded(b) for b in train]
val = masks(
    [encoded(b) for d, b in orders if "2011-10-01" <= d < "2011-11-01"],
    np.random.default_rng(613),
)
models = [
    (name + (" extended" if ext else ""), *fit(flag, seed, training, val, ext))
    for ext in (False, True)
    for name, flag in [("Two-tower", False), ("MLP tower", True)]
    for seed in (77, 83, 97)
]
test = [b for d, b in orders if d >= "2011-11-01"]
xs, ys = masks([encoded(b) for b in test], np.random.default_rng(614))
holdout = json.dumps(dict(contexts=xs, labels=ys)).encode()
if (
    hashlib.sha256(holdout).hexdigest()
    != "9dd10a87216457beea8384295e21cc691be84372540503fa7df8fe04f410db0a"
):
    raise ValueError("Holdout differs from frozen evaluation")
blob = Path("src/basket.bin").read_bytes()
if (
    hashlib.sha256(blob).hexdigest()
    != "9838d2da7c126b45e1c1f93f283bdd958eef9238db710fee07c48b96a18a2548"
):
    raise ValueError("Model digest mismatch")
w = np.frombuffer(blob, "i1", offset=4 * N).reshape(N, N) * np.frombuffer(
    blob, "<f4", N
)
weights = torch.from_numpy(np.vstack([w, np.zeros((1, N), dtype="f4")]))
baseline = evaluate(lambda x: weights[x].sum(1), xs, ys, True)
report = dict(
    cases=len(ys),
    tailCases=int(sum(y >= N // 2 for y in ys)),
    excluded=len(test) - len(ys),
    unseenItems=sum(k not in counts for b in test for k in b),
    totalItems=sum(map(len, test)),
    emptyContextPopularityHits=int(sum(y < 10 for y in ys)),
    models={"EASE": [baseline]},
)
for name, model, stats in models:
    report["models"].setdefault(name, []).append({**stats, **evaluate(model, xs, ys)})
Path("src/challengers.json").write_text(json.dumps(report, indent=2) + "\n")
print(
    [(name, [r["hits"] for r in results]) for name, results in report["models"].items()]
)
