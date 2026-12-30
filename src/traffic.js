import { replay } from "./engine.js";

function arrivals(pairs, speed) {
  let ticks = 0;
  return pairs.map(([gap, size], id) => {
    if (!Number.isSafeInteger(gap) || gap < 0 || ![8, 32, 128].includes(size))
      throw Error("Unexpected traffic data");
    if (id) ticks += gap;
    return { id, at: ticks / (10000 * speed), size };
  });
}

export function azureWorkloads(data, configs, profile) {
  return [
    ["Code", "code", 8819],
    ["Chat", "conv", 19366],
  ].map(([name, key, count]) => {
    const pairs = data[key];
    if (pairs?.length !== count) throw Error("Traffic file is incomplete");
    // No selection by density or measured latency. Device work is fixed in advance.
    const original = arrivals(pairs, 1);
    const trace = arrivals(pairs.slice(-600), 1000);
    const model = configs.map((c) => {
      const { p99, late, busy } = replay(original, c, 10, profile);
      return { p99, late, busy };
    });
    return {
      name,
      trace,
      source: {
        key,
        sha256: data.sha256[key],
        count,
        spanMs: original.at(-1).at,
        model,
        firstRow: count - 599,
        speed: 1000,
      },
    };
  });
}
