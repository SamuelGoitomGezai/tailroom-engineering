import { exampleTrace, splitTrace } from "./holdout.js";
let csv = null,
  loading = false,
  invalid = false,
  revision = 0;
const el = (id) => document.getElementById(id);
let worker, latest;
const buttons = [
  "raceCPU",
  "raceGPU",
  "cpu",
  "gpu",
  "azure",
  "ownFile",
  "useShift",
  "clearTrace",
];
function finish(message) {
  worker?.terminate();
  worker = null;
  buttons.forEach((id) => (el(id).disabled = false));
  el("halt").hidden = true;
  el("raceStatus").textContent = message;
}
function ms(n) {
  return n < 0.005 ? "&lt;0.005" : n.toFixed(2);
}
function render(result) {
  latest = result;
  const c = result.configs[1];
  const real = result.workload === "azure";
  const personal = result.workload === "csv";
  el("modeled").hidden = !real;
  el("gap").hidden = !real;
  el("headings").replaceChildren(
    ...[
      "p99",
      ...result.rows.map((r) => (r.name === "Large lists" ? "Large" : r.name)),
      "Late",
    ].map((v) => {
      const th = document.createElement("th");
      th.textContent = v;
      return th;
    }),
  );
  if (real) {
    const details = result.rows.map((row, j) => {
      const line = document.createElement("p");
      const fastest = (times) =>
        result.scores[times.indexOf(Math.min(...times))].label;
      const observed = result.scores.map((s) => s.medians[j]);
      const prediction = fastest(row.predicted);
      const best = fastest(observed);
      const delta =
        observed[row.predicted.indexOf(Math.min(...row.predicted))] -
        Math.min(...observed);
      line.textContent =
        row.name +
        " · " +
        prediction +
        " had the lowest predicted p99. " +
        (delta < 0.1
          ? "It measured within 0.1 ms of the fastest result."
          : best + " was " + delta.toFixed(2) + " ms faster in the replay.");
      return line;
    });
    el("gap").replaceChildren(...details);
    el("native").innerHTML = result.scores
      .map(
        (s, i) =>
          "<tr><td>" +
          s.label +
          "</td>" +
          result.rows
            .map((r) => "<td>" + ms(r.source.model[i].p99) + "</td>")
            .join("") +
          "</tr>",
      )
      .join("");
  }
  el("measured").textContent = real
    ? "Measured · last 600 per trace · 1,000× pace"
    : personal
      ? "Measured · held-out second half · six orders"
      : "Measured · synthetic traffic";
  el("raceTable").innerHTML = result.scores
    .map(
      (s) =>
        "<tr><td>" +
        s.label +
        "</td>" +
        s.medians.map((v) => "<td>" + ms(v) + "</td>").join("") +
        "<td>" +
        s.late +
        "</td></tr>",
    )
    .join("");
  el("fixedPolicy").textContent =
    "Tuned policy · " +
    (c.grouped ? "size groups" : "FIFO") +
    " · cap " +
    c.cap +
    " · " +
    c.wait +
    " ms hold. Median p99 in ms. Late counts cover " +
    result.rows
      .reduce(
        (sum, row) => sum + row.samples[0].reduce((s, r) => s + r.n, 0),
        0,
      )
      .toLocaleString("en-US") +
    " requests per policy.";
  const { counts, passes, rows } = result.rollout;
  const late = rows.some((r) => r.lateChange > 0);
  el("liveVerdict").textContent =
    (passes
      ? "Adaptive clears the pilot rule. "
      : "Keep the tuned queue under the pilot rule. ") +
    "At 0.10 ms, adaptive won " +
    counts.adaptive +
    " rounds, tuned won " +
    counts.tuned +
    " and " +
    counts.close +
    " were too close. " +
    (late
      ? "Adaptive also missed more deadlines on at least one workload. "
      : "") +
    "Switch only if adaptive wins two thirds of rounds on every workload without extra misses.";
  el("raceResult").hidden = false;
  const tried = new Set([
    ...(el("quickReview").dataset.runs || "").split(",").filter(Boolean),
    result.mode.toLowerCase(),
  ]);
  el("quickReview").dataset.runs = [...tried].join(",");
  el("quickReview").onclick = () => {
    const form = el("studyForm");
    if (!form.elements.run.value)
      form.elements.run.value = tried.size > 1 ? "both" : [...tried][0];
    el("helpPrompt").textContent =
      "Could you tell which queue to choose? Check the selection and tell me what made it difficult.";
  };
  finish(
    result.mode +
      " · " +
      (result.choice
        ? result.choice + " led on aggregate timing."
        : "No clear winner. The top two finished within 0.1 ms and had equal misses."),
  );
}
function start(mode) {
  if (worker || el("cpu").disabled) return;
  if (loading || invalid) {
    el("ownTrial").open = true;
    el("raceStatus").textContent = loading
      ? "Reading file…"
      : "Correct the CSV or clear it before running.";
    return;
  }
  el("raceResult").hidden = true;
  buttons.forEach((id) => (el(id).disabled = true));
  el("halt").hidden = false;
  el("raceStatus").textContent =
    "Measuring " + mode + " · keep this tab visible";
  try {
    const w = new Worker(new URL("./trial-worker.js", import.meta.url), {
      type: "module",
    });
    worker = w;
    w.onerror = () => {
      if (worker === w) finish("Could not start. Retry with CPU.");
    };
    w.onmessage = ({ data }) => {
      if (w !== worker) return;
      if (data.error) return finish(data.error);
      if (data.progress)
        el("raceStatus").textContent = mode + " · " + data.progress;
      if (data.result) render(data.result);
    };
    w.postMessage({ mode, production: el("azure").checked, csv });
  } catch (err) {
    finish(err.message);
  }
}
function selectTrace() {
  el("raceResult").hidden = true;
  el("aboutTrace").hidden = !el("azure").checked;
  el("raceStatus").textContent = el("azure").checked
    ? "Azure · 18 measured runs · 10,800 requests on this device"
    : "Synthetic · 27 measured runs · 16,200 requests on this device";
}
function clearCustom() {
  revision++;
  csv = null;
  invalid = false;
  loading = false;
  el("ownFile").value = "";
  el("clearTrace").hidden = true;
  el("traceNote").textContent = "";
  el("trialLabel").textContent = "ON THIS DEVICE · NEW TRAFFIC";
  selectTrace();
}
function useTrace(value, label) {
  const { train, trace, speed } = splitTrace(value);
  csv = value;
  el("traceNote").dataset.error = "false";
  el("traceNote").textContent =
    label +
    " · " +
    train.length +
    " for tuning · " +
    trace.length +
    " held out · " +
    speed +
    "× speed. Select Test CPU or Test WebGPU.";
  el("trialLabel").textContent = "ON THIS DEVICE · " + label.toUpperCase();
  el("raceStatus").textContent =
    "Six orders · " +
    (trace.length * 18).toLocaleString("en-US") +
    " requests · results exclude the CSV";
}
function prepare() {
  clearCustom();
  el("azure").checked = false;
  selectTrace();
  el("clearTrace").hidden = false;
  el("ownTrial").open = true;
}
el("ownFile").onchange = async (event) => {
  const file = event.target.files[0];
  if (!file) return;
  prepare();
  const token = revision;
  loading = true;
  try {
    if (file.size > 500000) throw Error("Use a CSV under 500 KB.");
    const value = await file.text();
    if (token === revision) useTrace(value, "Local CSV");
  } catch (e) {
    if (token !== revision) return;
    invalid = true;
    el("traceNote").dataset.error = "true";
    el("traceNote").textContent = e.message;
    el("raceStatus").textContent =
      "Correct the CSV or clear it before running.";
  } finally {
    if (token === revision) loading = false;
  }
};
el("useShift").onclick = () => {
  prepare();
  useTrace(exampleTrace(), "Synthetic shift");
};
el("clearTrace").onclick = clearCustom;
el("azure").onchange = clearCustom;
function linked() {
  if (location.hash === "#ownTrial") el("ownTrial").open = true;
  if (location.hash === "#replay" && !worker) {
    clearCustom();
    el("azure").checked = true;
    selectTrace();
  }
}
document.querySelector(".traceJump").onclick = () =>
  (el("ownTrial").open = true);
window.addEventListener("hashchange", linked);
linked();
el("raceCPU").onclick = () => start("CPU");
el("raceGPU").onclick = () => start("WebGPU");
el("halt").onclick = () => finish("Stopped. Partial results discarded.");
document.addEventListener("visibilitychange", () => {
  if (document.hidden && worker)
    finish("Stopped while hidden. Run again in the foreground.");
});
el("exportRace").onclick = () => {
  const a = document.createElement("a");
  a.href = URL.createObjectURL(
    new Blob([JSON.stringify(latest, null, 2)], { type: "application/json" }),
  );
  a.download =
    "tailroom-" + latest.mode + "-" + latest.workload + "-trials.json";
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 2000);
};
