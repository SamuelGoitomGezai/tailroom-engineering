export const caps = [1, 2, 4, 8, 16];
export const sizes = [8, 32, 128];
export const waits = [0, 0.5, 1, 2, 4];
export const baseline = { cap: 8, wait: 2, grouped: false };
export const synthetic = Array.from(
  { length: 9 },
  (_, k) => 0.32 + 0.00105 * (8 << k),
);
export function cost(profile, rows) {
  const k = Math.min(7, Math.floor(Math.log2(rows / 8)));
  return profile[k] + (profile[k + 1] - profile[k]) * (rows / (8 << k) - 1);
}

export function generate(seed, scenario, rps, n = 3000) {
  const rand = () => {
    seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0;
    return (seed + 0.5) / 4294967296;
  };
  let at = 0;
  return Array.from({ length: n }, (_, id) => {
    const phase = (id % (n / 2)) / (n / 2);
    const spike = phase > 0.38 && phase < 0.71;
    const scale = scenario === "burst" && spike ? 2.2 : 1;
    at += (-Math.log(rand()) * 1000) / (rps * scale);
    const p = rand();
    const size =
      scenario === "heavy"
        ? p < 0.5
          ? 128
          : 32
        : p < 0.15
          ? 128
          : p < 0.46
            ? 32
            : 8;
    return { id, at, size };
  });
}

export function parseCSV(text) {
  const lines = text.trim().split(/\r?\n/);
  if (lines.shift()?.trim() !== "arrival_ms,candidates")
    throw Error("Expected header: arrival_ms,candidates");
  if (lines.length < 20 || lines.length > 10000)
    throw Error("Use 20–10,000 requests.");
  let prev = 0;
  return lines.map((line, id) => {
    const [a, s, extra] = line.trim().split(",");
    const at = Number(a),
      size = Number(s);
    if (
      !/^\d+(\.\d+)?$/.test(a) ||
      at < prev ||
      at > 86400000 ||
      !["8", "32", "128"].includes(s) ||
      extra !== undefined
    )
      throw Error(
        "Row " +
          (id + 2) +
          ": use sorted times in ms (0–86400000) and 8, 32 or 128 candidates.",
      );
    prev = at;
    return { at, size, id };
  });
}

// Non-preemptive, work-conserving once full or timed out. Only the arrival
// event below can expose new work. Separate FIFOs share one execution slot.
// An adaptive service decision never consults a future arrival. Anchor each
// batch at the oldest waiting request and consider FIFO and same-width prefixes.
function adaptiveDispatcher(trace, { profile, deadline }) {
  const queues = sizes.map(() => ({ items: [], head: 0 }));
  let next = 0;
  return (t) => {
    while (next < trace.length && trace[next].at <= t) {
      const r = trace[next++];
      queues[sizes.indexOf(r.size)].items.push(r);
    }
    const waiting = queues
      .flatMap((q) => q.items.slice(q.head, q.head + 16))
      .sort((a, b) => a.at - b.at || a.id - b.id)
      .slice(0, 16);
    if (!waiting.length) return { wake: trace[next]?.at ?? Infinity };
    const first = waiting[0],
      q = queues[sizes.indexOf(first.size)];
    let best;
    for (const items of [waiting, q.items.slice(q.head, q.head + 16)]) {
      let width = 0;
      for (let i = 0; i < items.length; i++) {
        width = Math.max(width, items[i].size);
        const rows = (i + 1) * width;
        const time = cost(profile, rows);
        const over = Math.max(0, t + time - first.at - deadline);
        const unit = time / (i + 1);
        if (
          !best ||
          over < best.over ||
          (over === best.over && unit < best.unit)
        )
          best = { items, n: i + 1, rows, over, unit };
      }
    }
    const chunk = best.items.slice(0, best.n);
    for (const r of chunk) queues[sizes.indexOf(r.size)].head++;
    return { chunk, rows: best.rows };
  };
}

export function dispatcher(trace, config) {
  if (config.adaptive) return adaptiveDispatcher(trace, config);
  const { cap, wait, grouped } = config;
  const queues = (grouped ? sizes : [0]).map(() => ({ items: [], head: 0 }));
  let next = 0;
  return (t) => {
    while (next < trace.length && trace[next].at <= t) {
      const req = trace[next++];
      queues[grouped ? sizes.indexOf(req.size) : 0].items.push(req);
    }
    let wake = trace[next]?.at ?? Infinity;
    let selected,
      oldest = Infinity;
    for (const q of queues) {
      const first = q.items[q.head];
      if (!first) continue;
      const due = first.at + wait;
      if (due <= t || q.items.length - q.head >= cap) {
        if (first.at < oldest) {
          selected = q;
          oldest = first.at;
        }
      } else wake = Math.min(wake, due);
    }
    if (!selected) return { wake };
    const chunk = selected.items.slice(selected.head, selected.head + cap);
    selected.head += chunk.length;
    const rows = Math.max(...chunk.map((r) => r.size)) * chunk.length;
    return { chunk, rows };
  };
}

export function replay(trace, config, deadline, profile = synthetic) {
  const take = dispatcher(trace, config);
  const results = [],
    batches = [];
  let t = 0,
    busy = 0,
    padded = 0,
    useful = 0,
    late = 0;
  while (results.length < trace.length) {
    const { chunk, rows, wake } = take(t);
    if (!chunk) {
      t = wake;
      continue;
    }
    const duration = cost(profile, rows);
    const end = t + duration;
    batches.push({ start: t, end, rows, count: chunk.length });
    for (const r of chunk) {
      const latency = end - r.at;
      results.push({ ...r, latency, start: t, end, batch: batches.length - 1 });
      useful += r.size;
      if (latency > deadline) late++;
    }
    busy += duration;
    padded += rows;
    t = end;
  }
  results.sort((a, b) => a.id - b.id);
  const sorted = results.map((r) => r.latency).sort((a, b) => a - b);
  const percentile = (p) => sorted[Math.ceil(p * sorted.length) - 1];
  return {
    results,
    batches,
    late,
    busy,
    padded,
    useful,
    p99: percentile(0.99),
    p50: percentile(0.5),
    waste: 1 - useful / padded,
    n: results.length,
  };
}

export function split(trace) {
  const mid = Math.floor(trace.length / 2);
  return [trace.slice(0, mid), trace.slice(mid)];
}

// Rank feasible policies by busy time. When infeasible, degrade by miss count.
export function tune(training, deadline, profile = synthetic) {
  const candidates = [];
  for (const cap of caps)
    for (const wait of waits)
      for (const grouped of [false, true]) {
        if (cap === 1 && (wait !== 0 || grouped)) continue;
        const config = { cap, wait, grouped };
        const { n, late, busy, p99 } = replay(
          training,
          config,
          deadline,
          profile,
        );
        candidates.push({
          config,
          late,
          busy,
          p99,
          penalty: 100 * late <= n ? 0 : late,
        });
      }
  candidates.sort(
    (a, b) => a.penalty - b.penalty || a.busy - b.busy || a.p99 - b.p99,
  );
  return candidates;
}
