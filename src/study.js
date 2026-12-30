import { renderRollout } from "./rollout.js";
const $ = (id) => document.getElementById(id);
function median(values) {
  const ordered = [...values].sort((a, b) => a - b);
  return (
    (ordered[Math.floor((ordered.length - 1) / 2)] +
      ordered[Math.floor(ordered.length / 2)]) /
    2
  );
}

async function renderStudy() {
  const response = await fetch("./src/cuda.json");
  if (!response.ok) throw Error("Recording unavailable");
  const record = await response.json();
  const { fifo, grouped } = record.runs;
  const med = (rows) => median(rows.map((r) => r.p99)).toFixed(2);
  $("fifoT4").textContent = med(fifo);
  $("groupT4").textContent = med(grouped);
  const wins = fifo.filter((r, i) => r.p99 < grouped[i].p99).length;
  const misses = fifo.concat(grouped).reduce((n, r) => n + r.late, 0);
  $("finding").textContent =
    "FIFO had lower p99 in " +
    wins +
    " of " +
    fifo.length +
    " pairs. " +
    misses +
    " missed deadlines across " +
    record.checked_scores.toLocaleString("en-US") +
    " requests.";
  $("pairRows").innerHTML = fifo
    .map(
      (row, i) =>
        "<tr><td>" +
        (i + 1) +
        "</td><td>" +
        row.p99.toFixed(3) +
        "</td><td>" +
        grouped[i].p99.toFixed(3) +
        "</td><td>" +
        row.batches +
        " / " +
        grouped[i].batches +
        "</td></tr>",
    )
    .join("");
}
renderStudy().catch(() => {
  $("finding").textContent = "Could not load the recording. Try refreshing.";
});

const form = $("studyForm");
const run = () => document.querySelector('input[name="run"]:checked')?.value;
let pendingId;
form.onsubmit = async (event) => {
  event.preventDefault();
  if ($("sendOpinion").disabled) return;
  pendingId ??= crypto.randomUUID();
  const data = {
    id: pendingId,
    clarity: form.elements.clarity.value,
    focus: form.elements.focus.value,
    run: run(),
  };
  $("sendOpinion").disabled = true;
  $("reply").textContent = "Sending…";
  try {
    const res = await fetch("https://tailroom.samuel-goito-0401.chatgpt.site/api/feedback", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(data),
      credentials: "omit",
      signal: AbortSignal.timeout(12000),
    });
    if (![201, 204].includes(res.status)) throw Error("No acknowledgement");
    $("reply").textContent = "Thank you. Your feedback was saved.";
    form.hidden = true;
  } catch {
    $("reply").textContent =
      "No confirmation received. Retry to check without sending a duplicate.";
    $("sendOpinion").disabled = false;
  }
};

async function adaptiveStudy() {
  const response = await fetch("./src/adaptive-t4.json");
  if (!response.ok) throw Error("Missing trial");
  const record=await response.json();
  const { runs } = record;
  renderRollout(record);
  let wins = 0,
    total = 0,
    lower = 0,
    gaps = 0;
  const rows = [];
  for (const [key, label] of Object.entries({
    code: "Code",
    conv: "Chat",
    steady: "Steady",
    burst: "Burst",
    heavy: "Heavy",
  })) {
    const { fifo, tuned, adaptive } = runs[key];
    const values = [fifo, tuned, adaptive].map((samples) =>
      median(samples.map((r) => r.p99)),
    );
    const ahead = adaptive.filter((r, i) => r.p99 < tuned[i].p99).length;
    wins += ahead;
    total += adaptive.length;
    lower += Number(values[2] < values[1]);
    gaps += Number(values[1] - values[2] >= 0.1);
    const row = document.createElement("tr");
    for (const value of [
      label,
      ...values.map((v) => v.toFixed(2)),
      ahead + "/" + adaptive.length,
    ]) {
      const cell = document.createElement("td");
      cell.textContent = value;
      row.append(cell);
    }
    rows.push(row);
  }
  $("adaptiveRows").replaceChildren(...rows);
  $("adaptiveFinding").textContent =
    "Adaptive beat tuned on median p99 in " +
    lower +
    " of " +
    rows.length +
    " workloads, but in only " +
    wins +
    " of " +
    total +
    " individual rounds. The median gap reached 0.1 ms in " +
    gaps +
    " of " +
    rows.length +
    " workloads.";
  $("adaptiveDetails").hidden = false;
}
adaptiveStudy().catch(() => {
  $("pick").textContent="Recording unavailable. Refresh to retry.";
  $("adaptiveFinding").textContent =
    "Could not load the recorded T4 comparison. Refresh to retry.";
});
