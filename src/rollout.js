import { assess, recordedGroups } from "./decision.js";
const get = (id) => document.getElementById(id);
const el = (tag, cls, text = "") => {
  const node = document.createElement(tag);
  node.className = cls;
  node.textContent = text;
  return node;
};
export function renderRollout(record) {
  const groups = recordedGroups(record);
  const input = get("margin");
  const presets = [...document.querySelectorAll("[data-code-margin]")];
  const dots = [];
  const workload = get("workload");
  const limit =
    Math.ceil(
      Math.max(
        0.5,
        ...groups.flatMap((g) =>
          g.tuned.map((t, i) => Math.abs(t.p99 - g.adaptive[i].p99)),
        ),
      ) * 2,
    ) / 2;
  const plot = get("pairPlot");
  const axis = el("div", "axisPair");
  axis.append(
    el("span", "", "−" + limit + " ms"),
    el("span", "", "0"),
    el("span", "", "+" + limit + " ms"),
  );
  const initial = assess(groups);
  const codeRow = initial.rows.find((r) => r.name === "Code");
  const pivot = [...codeRow.pairs].sort((a, b) => b.delta - a.delta)[
    codeRow.needed - 1
  ];
  let selected, pivotDot;
  function inspect(dot) {
    selected?.setAttribute("aria-pressed", "false");
    selected = dot;
    dot.setAttribute("aria-pressed", "true");
    get("pairDetail").textContent = dot.title;
  }
  for (const row of initial.rows) {
    const line = el("div", "traceRow");
    const lane = el("div", "track");
    line.append(el("span", "traceName", row.name), lane);
    for (const pair of row.pairs) {
      const dot = el("button", "point");
      dot.type = "button";
      dot.style.left = 50 + (pair.delta / limit) * 50 + "%";
      dot.style.top = (pair.round - 1) * 11 + 10 + "px";
      dot.setAttribute("aria-pressed", "false");
      dot.title =
        row.name +
        " · Round " +
        pair.round +
        " · Tuned " +
        pair.tuned.toFixed(3) +
        " ms · Adaptive " +
        pair.adaptive.toFixed(3) +
        " ms";
      dot.setAttribute("aria-label", dot.title);
      dot.onclick = () => inspect(dot);
      dot.onfocus = () => inspect(dot);
      if (pair === pivot) pivotDot = dot;
      dots.push(dot);
      lane.append(dot);
    }
    plot.append(line);
  }
  plot.append(axis);
  inspect(dots[0]);
  function update() {
    const visible = groups.filter(
      (g) => !workload.value || g.name === workload.value,
    );
    const { counts, rows, margin, passes } = assess(
      visible,
      Number(input.value),
    );
    const passed = rows.filter((r) => r.passes).length;
    get("pick").textContent = passes
      ? "Try adaptive in a pilot."
      : "Keep the tuned queue.";
    get("whyPick").textContent = workload.value
      ? workload.value +
        " only · " +
        rows[0].support +
        (rows[0].support === 1 ? " win" : " wins") +
        " in 3 rounds for adaptive. Two wins are required with no extra deadline misses. This decision applies only to " +
        workload.value +
        "."
      : passed +
        " of 5 workloads meet the two-win rule. All 27,000 requests met the 10 ms deadline.";
    for (const [i, line] of [...plot.querySelectorAll(".traceRow")].entries()) {
      line.hidden = !visible.includes(groups[i]);
    }
    if (selected.closest(".traceRow").hidden)
      inspect(plot.querySelector(".traceRow:not([hidden]) .point"));
    get("fixedWins").textContent = counts.tuned;
    get("adaptWins").textContent = counts.adaptive;
    get("closeWins").textContent = counts.close;
    get("cutoff").textContent = margin.toFixed(2) + " ms";
    const code = workload.value === "Code";
    for (const button of presets) {
      const chosen = code && margin === Number(button.dataset.codeMargin);
      button.setAttribute("aria-pressed", String(chosen));
    }
    get("codeStory").hidden = !code;
    if (code) {
      const outcome = rows[0].pairs[pivot.round - 1].result;
      get("codeReason").textContent =
        "Round " +
        pivot.round +
        " decides it. Adaptive saved " +
        (pivot.delta * 1000).toFixed(0) +
        " µs there. That " +
        (outcome === "adaptive" ? "clears" : "falls short of") +
        " your " +
        (margin * 1000).toFixed(0) +
        " µs minimum.";
    }
    input.style.setProperty("--pct", (margin / Number(input.max)) * 100 + "%");
    input.setAttribute("aria-valuetext", get("cutoff").textContent);
    plot.style.setProperty("--band", (margin / limit) * 100 + "%");
    assess(groups, margin)
      .rows.flatMap((r) => r.pairs)
      .forEach((p, i) => (dots[i].dataset.outcome = p.result));
  }
  function tryCode(value) {
    workload.value = "Code";
    input.value = value;
    update();
    inspect(pivotDot);
  }
  for (const button of presets) {
    button.disabled = false;
    button.onclick = () => tryCode(button.dataset.codeMargin);
  }
  get("codeReview").onclick = () => {
    if (!document.querySelector('#studyForm input[name="run"]:checked'))
      document.querySelector('#studyForm input[value="reference"]').checked =
        true;
  };
  workload.disabled = false;
  workload.onchange = update;
  input.disabled = false;
  input.oninput = update;
  get("resetMargin").onclick = () => {
    workload.value = "";
    input.value = "0.10";
    update();
    inspect(dots[0]);
  };
  if (new URLSearchParams(location.search).get("try") === "code")
    tryCode("0.05");
  else update();
}
