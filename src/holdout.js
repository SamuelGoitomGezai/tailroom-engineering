import { parseCSV, generate } from "./engine.js";

export function splitTrace(csv) {
  if (csv.length > 500000) throw Error("Use a CSV under 500 KB.");
  const input = parseCSV(csv);
  if (input.length < 1200)
    throw Error("Use at least 1,200 requests for a measured trial.");
  const cut = Math.floor(input.length / 2);
  // Derive the time divisor from the first half alone. A long holdout must be
  // rejected instead of silently adjusting the calibration to the test set.
  const span = input[cut - 1].at - input[0].at;
  const speed = Math.max(1, Math.ceil(span / 600));
  function rebase(events) {
    return events.map(({ at, size }, id) => ({
      id,
      size,
      at: (at - events[0].at) / speed,
    }));
  }
  const train = rebase(input.slice(0, cut)),
    trace = rebase(input.slice(cut));
  if (trace.at(-1).at > 2000)
    throw Error(
      "The test half is too sparse for this replay. Choose a shorter, more even interval.",
    );
  return { train, trace, speed };
}

export function exampleTrace() {
  const train = generate(712, "steady", 1900, 1200);
  const test = generate(713, "heavy", 5200, 1200);
  const shifted = test.map((r) => ({ ...r, at: r.at + train.at(-1).at }));
  return (
    "arrival_ms,candidates\n" +
    [...train, ...shifted].map((r) => r.at.toFixed(6) + "," + r.size).join("\n")
  );
}

// Six distinct orders. Every strategy runs twice in each position.
export const orders = [
  [0, 1, 2],
  [1, 2, 0],
  [2, 0, 1],
  [2, 1, 0],
  [1, 0, 2],
  [0, 2, 1],
];
