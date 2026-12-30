import { generate, replay, tune, baseline } from "./engine.js";
import { profileKernel, runner, live } from "./bench.js";
import { azureWorkloads } from "./traffic.js";
import { orders, splitTrace } from "./holdout.js";
import { assess, measuredGroups } from "./decision.js";
import { loadModel } from "./model.js";

export const regimes = [
  ["Steady", "steady", 1900],
  ["Spike", "burst", 3800],
  ["Large lists", "heavy", 5200],
];
export const names = ["FIFO", "Tuned", "Adaptive"];
const deadline = 10;
export function chooseFixed(
  profile,
  training = regimes.map(([, scenario, rps], i) =>
    generate(901 + i, scenario, rps, 600),
  ),
) {
  // Score calibration traffic only, never the measured holdout.
  const candidates = new Map();
  training.forEach((trace) => {
    for (const c of tune(trace, deadline, profile)) {
      const key = JSON.stringify(c.config);
      const r = candidates.get(key) ?? {
        config: c.config,
        worst: 0,
        late: 0,
        busy: 0,
      };
      r.worst = Math.max(r.worst, c.p99);
      r.late += c.late;
      r.busy += c.busy;
      candidates.set(key, r);
    }
  });
  return [...candidates.values()].sort(
    (a, b) => a.late - b.late || a.worst - b.worst || a.busy - b.busy,
  )[0].config;
}

export function trials(seed = 1201, n = 600) {
  return regimes.map(([name, scenario, rps], i) => ({
    name,
    seed: seed + i,
    trace: generate(seed + i, scenario, rps, n),
  }));
}

export function policies(profile, training) {
  return [
    baseline,
    chooseFixed(profile, training),
    { adaptive: true, profile, deadline },
  ];
}

export function summarize(rows) {
  const median = (values) => {
    const sorted = values.toSorted((a, b) => a - b);
    const i = Math.floor(values.length / 2);
    return values.length % 2 ? sorted[i] : (sorted[i - 1] + sorted[i]) / 2;
  };
  const scores = names.map((label, i) => {
    const medians = rows.map((r) => median(r.samples[i].map((s) => s.p99)));
    return {
      label,
      medians,
      worst: Math.max(...medians),
      late: rows.reduce(
        (sum, r) => sum + r.samples[i].reduce((v, s) => v + s.late, 0),
        0,
      ),
    };
  });
  const order = scores.toSorted((a, b) => a.late - b.late || a.worst - b.worst);
  const close =
    order[0].late === order[1].late && order[1].worst - order[0].worst < 0.1;
  return { scores, choice: close ? null : order[0].label };
}

export async function trialRun(mode, progress, production = false, csv = null) {
  const custom = csv === null ? null : splitTrace(csv);
  const weights = await loadModel(),
    kernel = await runner(mode, weights);
  try {
    const { profile, raw } = await profileKernel(kernel, (n) =>
      progress("Calibrating " + n + " rows"),
    );
    const configs = policies(profile, custom ? [custom.train] : undefined);
    const rows = [];
    let workloads = trials();
    if (custom) {
      workloads = [
        {
          name: "Holdout",
          trace: custom.trace,
          source: {
            train: custom.train.length,
            test: custom.trace.length,
            speed: custom.speed,
          },
        },
      ];
    } else if (production) {
      const response = await fetch(new URL("./azure.json", import.meta.url));
      if (!response.ok)
        throw Error("Could not load Azure traces. Refresh to try again.");
      progress("Modeling 28,185 arrivals at original pace");
      workloads = azureWorkloads(await response.json(), configs, profile);
    }
    for (const { name, seed, trace, source } of workloads) {
      const expected = trace.map((r) => {
        const a = (r.id * 137) % 1024;
        let max = -Infinity;
        for (let j = 0; j < r.size; j++) {
          const col = (a + 300 + j) % 1024;
          let score = 0;
          for (let k = 0; k < 4; k++)
            score += weights[((a + 23 * k) % 1024) * 1024 + col];
          max = Math.max(max, score);
        }
        return max;
      });
      const verify = (r, v) => {
        if (Math.abs(expected[r.id] - v) > 1e-5)
          throw Error("Score mismatch at request " + r.id);
      };
      const samples = configs.map(() => []);
      const predicted = configs.map(
        (c) => replay(trace, c, deadline, profile).p99,
      );
      const rounds = custom ? 6 : 3;
      for (let round = 0; round < rounds; round++)
        for (const i of orders[round]) {
          progress(
            name + " · " + names[i] + " · " + (round + 1) + "/" + rounds,
          );
          samples[i].push(
            await live(trace, configs[i], deadline, kernel, undefined, verify),
          );
        }
      rows.push({ name, seed, source, predicted, samples });
    }
    return {
      mode,
      rollout: assess(measuredGroups(rows)),
      workload: custom ? "csv" : production ? "azure" : "synthetic",
      profile,
      raw,
      configs,
      rows,
      deadline,
      ...summarize(rows),
    };
  } finally {
    kernel.close();
  }
}
