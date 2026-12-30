// A practical rollout rule, not a significance test. Rounds share traffic.
export function assess(groups, margin = 0.1) {
  if (!groups.length || !Number.isFinite(margin) || margin < 0)
    throw Error("Invalid comparison");
  const counts = { adaptive: 0, tuned: 0, close: 0 };
  const rows = groups.map(({ name, tuned, adaptive }) => {
    if (tuned.length !== adaptive.length || tuned.length < 3)
      throw Error("Incomplete pair");
    let lateChange = 0;
    const pairs = tuned.map((a, i) => {
      const b = adaptive[i];
      for (const item of [a, b]) {
        if (
          !item ||
          !Number.isFinite(item.p99) ||
          item.p99 <= 0 ||
          !Number.isInteger(item.n) ||
          item.n < 1 ||
          !Number.isInteger(item.late) ||
          item.late < 0 ||
          item.late > item.n
        )
          throw Error("Invalid sample");
      }
      if (a.n !== b.n) throw Error("Different request counts");
      lateChange += b.late - a.late;
      // Round differences to nanoseconds before the inclusive margin comparison.
      const delta = Math.round((a.p99 - b.p99) * 1e6) / 1e6;
      const result =
        delta === 0 || Math.abs(delta) < margin
          ? "close"
          : delta > 0
            ? "adaptive"
            : "tuned";
      counts[result]++;
      return { delta, result, tuned: a.p99, adaptive: b.p99, round: i + 1 };
    });
    const needed = Math.ceil((pairs.length * 2) / 3);
    const support = pairs.filter((p) => p.result === "adaptive").length;
    return {
      name,
      pairs,
      lateChange,
      support,
      needed,
      passes: support >= needed && lateChange <= 0,
    };
  });
  return { margin, counts, rows, passes: rows.every((row) => row.passes) };
}

export function recordedGroups(record) {
  return Object.entries({
    code: "Code",
    conv: "Chat",
    steady: "Steady",
    burst: "Burst",
    heavy: "Heavy",
  }).map(([key, name]) => {
    const { tuned, adaptive } = record.runs[key];
    return { name, tuned, adaptive };
  });
}

export function measuredGroups(rows) {
  return rows.map(({ name, samples }) => ({
    name,
    tuned: samples[1],
    adaptive: samples[2],
  }));
}
