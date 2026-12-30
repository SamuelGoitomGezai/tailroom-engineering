import { evaluation } from "./results.js";
import {
  generate,
  split,
  tune,
  baseline,
  caps,
  waits,
  synthetic,
  replay,
  parseCSV,
} from "./engine.js";
import { initModel } from "./experience.js";

const $ = (id) => document.getElementById(id);
const canvas = document.querySelector("canvas");
const fmt = (n) => n.toLocaleString("en-US");
const ms = (n) => n.toFixed(2);
const pct = (n) => (n * 100).toFixed(1) + "%";
let local, custom, training, test, left, right, config, timer, best, cursor;
const dialog = $("dialog");
const fields = ["scenario", "rate", "deadline", "grouped", "cap", "wait"];
function flash(text) {
  $("toast").textContent = text;
  $("toast").hidden = false;
  clearTimeout(timer);
  timer = setTimeout(() => ($("toast").hidden = true), 3500);
}
function modal(html) {
  $("content").innerHTML = html;
  if (!dialog.open) dialog.showModal();
  dialog.scrollTop = 0;
}
function refresh() {
  const rate = +$("rate").value,
    budget = +$("deadline").value;
  const scenario = $("scenario").value;
  config = {
    cap: caps[+$("cap").value],
    wait: waits[+$("wait").value],
    grouped: $("grouped").value === "yes",
  };
  [training, test] = split(custom || generate(42, scenario, rate));
  const profile = local?.profile || synthetic;
  left = replay(test, baseline, budget, profile);
  right = replay(test, config, budget, profile);
  $("rate").disabled = $("scenario").disabled = !!custom;
  $("rateOut").textContent = custom ? "CSV" : fmt(rate);
  $("deadlineOut").textContent = budget + " ms";
  $("capOut").textContent = config.cap;
  $("waitOut").textContent = config.wait + " ms";
  for (const el of document.querySelectorAll(".lab input[type=range]")) {
    el.style.setProperty(
      "--pct",
      (100 * (el.value - el.min)) / (el.max - el.min) + "%",
    );
    el.setAttribute("aria-valuetext", $(el.id + "Out").textContent);
  }
  $("policyTag").textContent = best ? "TUNED" : "MANUAL";
  $("tuneNote").textContent = best
    ? best.penalty
      ? "No training policy met 99%. Showing fewest misses."
      : "Training winner · " + ms(best.p99) + " ms p99. Test results shown."
    : "Tunes on the first half. Scores on the second.";
  $("meta").textContent =
    fmt(test.length) +
    " held-out requests · " +
    (custom ? "CSV" : scenario + " / seed 42") +
    " · " +
    (local ? local.mode + " timing" : "synthetic timing");
  $("limit").textContent = budget + " ms budget";
  const pass = right.late * 100 <= test.length;
  $("badge").className = pass ? "" : "miss";
  $("badge").textContent = pass ? "✓ 99% MET" : "99% MISSED";
  function stat(title, value, unit, ref) {
    return (
      "<div><span>" +
      title +
      "</span><b>" +
      value +
      "<em> " +
      unit +
      "</em></b><strong>FIFO " +
      ref +
      "</strong></div>"
    );
  }
  $("metrics").innerHTML =
    stat("P99 latency", ms(right.p99), "ms", ms(left.p99) + " ms") +
    stat("Late requests", fmt(right.late), "", fmt(left.late)) +
    stat(
      "Worker busy",
      right.busy.toFixed(1),
      "ms",
      left.busy.toFixed(1) + " ms",
    );
  const diff = 1 - right.busy / left.busy;
  const time =
    Math.abs(diff) < 0.0005
      ? "the same worker time"
      : pct(Math.abs(diff)) + (diff > 0 ? " less" : " more") + " worker time";
  $("explain").innerHTML =
    "Padding accounts for <b>" +
    pct(right.waste) +
    "</b> of your processed rows, versus " +
    pct(left.waste) +
    " for FIFO. Your policy runs " +
    fmt(right.batches.length) +
    " batches and uses <b>" +
    time +
    "</b> on the same requests.";
  $("share").textContent = custom || local ? "Export run ↓" : "Share queue ↗";
  $("tip").hidden = true;
  cursor = undefined;
  draw();
}

function draw() {
  const ctx = canvas.getContext("2d"),
    dpr = window.devicePixelRatio || 1;
  const w = canvas.clientWidth,
    h = canvas.clientHeight;
  canvas.width = Math.round(w * dpr);
  canvas.height = Math.round(h * dpr);
  ctx.scale(dpr, dpr);
  const width = w - 42,
    height = h - 42,
    budget = +$("deadline").value;
  const step = Math.max(1, Math.ceil(test.length / (w < 450 ? 95 : 230)));
  const bins = (run) => {
    const values = [];
    for (let i = 0; i < test.length; i += step)
      values.push(
        Math.max(...run.results.slice(i, i + step).map((r) => r.latency)),
      );
    return values;
  };
  const a = bins(left),
    b = bins(right);
  const max = Math.ceil((Math.max(...a, ...b, budget) * 1.1) / 4) * 4;
  const x = (i) => 34 + (i * width) / (a.length - 1),
    y = (v) => 12 + height * (1 - v / max);
  function line(points, color, dash = [], weight = 1) {
    ctx.beginPath();
    for (const [px, py] of points) ctx.lineTo(px, py);
    ctx.strokeStyle = color;
    ctx.lineWidth = weight;
    ctx.setLineDash(dash);
    ctx.stroke();
  }
  ctx.font = "10px monospace";
  ctx.fillStyle = "#a0abb6";
  for (let i = 0; i <= 4; i++) {
    const v = (i * max) / 4;
    ctx.textAlign = "right";
    ctx.fillText(v, 28, y(v) + 3);
    line(
      [
        [34, y(v)],
        [w - 8, y(v)],
      ],
      "#303740",
    );
    ctx.textAlign = i === 0 ? "left" : i === 4 ? "right" : "center";
    ctx.fillText(
      fmt(Math.max(1, Math.round((i * test.length) / 4))),
      34 + (width * i) / 4,
      h - 9,
    );
  }
  line(
    [
      [34, y(budget)],
      [w - 8, y(budget)],
    ],
    "#a5afbb",
    [4, 4],
  );
  for (const [series, color] of [
    [a, "#ff9076"],
    [b, "#adff71"],
  ]) {
    const pts = series.map((v, i) => [x(i), y(v)]);
    line(pts, color, [], 1.9);
    const grad = ctx.createLinearGradient(0, 0, 0, h);
    grad.addColorStop(0, color + "42");
    grad.addColorStop(1, color + "02");
    ctx.lineTo(w - 8, y(0));
    ctx.lineTo(34, y(0));
    ctx.fillStyle = grad;
    ctx.fill();
  }
  $("chartNote").textContent =
    "Peak latency (ms) per " +
    step +
    " request" +
    (step > 1 ? "s" : "") +
    " · arrival order →";
  if (cursor != null) {
    const i = Math.max(
      0,
      Math.min(a.length - 1, Math.round(cursor * (a.length - 1))),
    );
    line(
      [
        [x(i), 12],
        [x(i), y(0)],
      ],
      "#ccd0d5",
      [2, 3],
    );
    const tip = $("tip");
    tip.hidden = false;
    tip.textContent =
      "Requests " +
      (i * step + 1) +
      "–" +
      Math.min((i + 1) * step, test.length) +
      "\nFIFO   " +
      ms(a[i]) +
      " ms\nYours  " +
      ms(b[i]) +
      " ms";
    tip.style.top = "8px";
    tip.style.left =
      Math.max(
        0,
        Math.min(
          w - tip.offsetWidth,
          x(i) + (cursor > 0.5 ? -tip.offsetWidth - 8 : 8),
        ),
      ) + "px";
  }
  return a.length;
}
canvas.onpointermove = (e) => {
  cursor = (e.offsetX - 34) / (canvas.clientWidth - 42);
  draw();
};
canvas.onblur = canvas.onpointerleave = () => {
  cursor = undefined;
  $("tip").hidden = true;
  draw();
};
canvas.onkeydown = (e) => {
  if (!["ArrowLeft", "ArrowRight"].includes(e.key)) return;
  e.preventDefault();
  cursor = Math.min(
    1,
    Math.max(
      0,
      (cursor ?? 0) + (e.key === "ArrowLeft" ? -1 : 1) / (draw() - 1),
    ),
  );
  draw();
};
new ResizeObserver(() => draw()).observe(canvas);

$("jump").onclick = () => document.querySelector("aside").scrollIntoView();
function change() {
  history.replaceState(null, "", location.pathname);
  best = null;
  refresh();
}
for (const id of fields) $(id).oninput = change;
$("reset").onclick = () => location.assign(location.pathname);
$("tune").onclick = () => {
  best = tune(training, +$("deadline").value, local?.profile)[0];
  $("cap").value = caps.indexOf(best.config.cap);
  $("wait").value = waits.indexOf(best.config.wait);
  $("grouped").value = best.config.grouped ? "yes" : "no";
  history.replaceState(null, "", location.pathname);
  refresh();
  if (innerWidth <= 740)
    document.querySelector(".plot").scrollIntoView({ block: "start" });
};
$("inspect").onclick = () => {
  const worst = right.results.reduce((a, b) => (a.latency > b.latency ? a : b));
  const index = right.results.indexOf(worst);
  const summary = (r, run) => {
    const batch = run.batches[r.batch];
    return (
      "Queue wait    " +
      ms(r.start - r.at) +
      " ms\nExecution     " +
      ms(r.end - r.start) +
      " ms\nResponse      " +
      ms(r.latency) +
      " ms\nBatch         " +
      batch.count +
      " requests / " +
      batch.rows +
      " rows"
    );
  };
  modal(
    "<h2>Request #" +
      (index + 1) +
      "</h2><p>Slowest response under your policy. This request ranks " +
      worst.size +
      " candidates. Both policies see it arrive at " +
      ms(worst.at) +
      " ms.</p><h3>Your policy</h3><pre>" +
      summary(worst, right) +
      "</pre><h3>FIFO · same request</h3><pre>" +
      summary(left.results[index], left) +
      "</pre>",
  );
};
$("methods").onclick = () =>
  modal(`<h2>How this lab works</h2>
<p>This is a queue simulation for ranking, with a single worker. It does not measure a production service.</p>
<h3>01 / Replay</h3><p>Each synthetic run uses 3,000 seeded requests with 8, 32 or 128 candidates. A launch spike speeds up arrivals 2.2× between 38% and 71% of each half by request index. Each half starts with an empty queue.</p>
<h3>02 / Batch</h3><p>FIFO takes up to 8 requests in order, waiting up to 2 ms to fill a batch. All requests pay for the longest candidate list in their batch. Grouping by size removes padding but can increase queue time. The oldest ready queue runs first. A busy worker can exceed the hold time.</p>
<h3>03 / Time</h3><p>Default execution time is 0.32 ms + 0.00105 ms per padded row. A device run replaces it with a piecewise linear curve from 9 measured sizes. Network, retries and other tenants are excluded.</p>
<h3>04 / Decide</h3><p>Auto-tuning evaluates 41 configurations on the first half. It minimizes worker busy time among policies meeting 99% on time. Otherwise it minimizes late requests first. All displayed scores use the second half. Repeated manual tuning on these results can bias your evaluation.</p>
<p>P99 is nearest-rank latency including queue time. Busy time sums execution over all batches. Every request finishes, including late ones.</p>`);

function download(name, text, type) {
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob([text], { type }));
  a.download = name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 5000);
}
$("export").onclick = () =>
  download(
    "tailroom-run.json",
    JSON.stringify({
      version: 1,
      trace: training.concat(test),
      split: training.length,
      deadline: +$("deadline").value,
      timing: local || { mode: "synthetic", profile: synthetic },
      baseline,
      config,
      best,
      left,
      right,
    }),
    "application/json",
  );
$("import").onclick = () => {
  modal(`<h2>Import a trace</h2><p>Use 20–10,000 sorted requests with relative arrival times in milliseconds and candidate counts of 8, 32 or 128. Remove identifiers. Files stay in your browser.</p>
  <pre>arrival_ms,candidates
0,32
0.42,128
1.2,8</pre><p><button id="sample">Download example CSV ↓</button></p>
  <input id="file" aria-label="CSV trace" type="file" accept=".csv"><p role="alert" id="problem"></p>`);
  $("sample").onclick = () =>
    download(
      "tailroom.csv",
      "arrival_ms,candidates\n" +
        generate(42, "burst", 3600)
          .map((r) => r.at + "," + r.size)
          .join("\n"),
      "text/csv",
    );
  $("file").onchange = async (e) => {
    try {
      const file = e.target.files[0];
      if (!file) return;
      if (file.size > 500000) throw Error("Use a file below 500 KB.");
      const rows = parseCSV(await file.text());
      if (!dialog.open || !e.target.isConnected) return;
      custom = rows;
      change();
      dialog.close();
      document.querySelector(".plot").scrollIntoView();
    } catch (error) {
      if ($("problem")) $("problem").textContent = error.message;
    }
  };
};
$("bench").onclick = () => document.getElementById("device").scrollIntoView();
initModel({
  modal,
  download,
  apply: (timing) => {
    local = timing;
    $("clear").hidden = !local;
    $("activeProfile").textContent = local
      ? local.mode + " · " + local.source + " · scorer timing only"
      : "Original synthetic cost model · adjust the workload below";
    change();
    $("sim").scrollIntoView();
  },
});
$("share").onclick = async () => {
  if (local || custom) return $("export").click();
  const url = new URL(location.pathname, location.origin);
  for (const id of fields) url.searchParams.set(id, $(id).value);
  url.hash = "sim";
  try {
    await navigator.clipboard.writeText(url.href);
    flash("Run link copied");
  } catch {
    modal("<h2>Share this run</h2><pre id='url'></pre>");
    $("url").textContent = url.href;
  }
};
const params = new URLSearchParams(location.search);
for (const id of fields) {
  const el = $(id),
    val = params.get(id);
  if (val === null) continue;
  if (
    el.options
      ? [...el.options].some((o) => o.value === val)
      : /^\d+$/.test(val) &&
        +val >= +el.min &&
        +val <= +el.max &&
        (+val - el.min) % (+el.step || 1) === 0
  )
    el.value = val;
}
refresh();

$("evidence").onclick = () =>
  modal(`<h2>Beyond one lucky run</h2>
<p>Fixed synthetic timings, 3,600 requests/s base load, 10 ms budget. Each workload runs seeds 1–20. Every policy sees the same held-out 1,500 requests per seed. Your current settings do not change these results.</p>
<table><thead><tr><th>Run / policy</th><th>Pass</th><th>P99 ms</th><th>Busy ms</th></tr></thead><tbody>
${evaluation.map((r) => "<tr><td>" + r.scenario + " / " + r.name + "</td><td>" + r.pass + "</td><td>" + r.meanP99ms + "</td><td>" + r.meanBusyMs + "</td></tr>").join("")}
</tbody></table>
<p>Pass counts runs with ≥99% on time. P99 and busy time are averages of 20 run-level values. Grouped uses the same cap and wait as FIFO. Tuned selects a policy per training half.</p>
<p>On heavy traffic, grouping cuts padding but increases p99. Waiting to fill a queue can cost more than the compute it saves.</p>
<button id="data">Download results ↓</button>`);
document.addEventListener("click", (e) => {
  if (e.target.id === "data")
    download(
      "tailroom-evaluation.json",
      JSON.stringify(evaluation, null, 2),
      "application/json",
    );
});
