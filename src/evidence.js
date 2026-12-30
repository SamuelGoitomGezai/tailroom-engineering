const files = ["service-run", "challengers", "full-rank"];
const median = (values) => {
  const a = [...values].sort((a, b) => a - b);
  return (a[Math.floor(a.length / 2)] + a[Math.floor((a.length - 1) / 2)]) / 2;
};
const mid = (rows, key) => median(rows.map((r) => r[key]));
const sum = (rows, key) => rows.reduce((v, r) => v + r[key], 0);
const fmt = (n) => n.toLocaleString("en-US", { maximumFractionDigits: 0 });
const views = [
  (runs) => ({
    title: "What breaks under load?",
    columns: ["Phase", "Clients", "Served", "Rejected", "p99 ms"],
    rows: ["steady", "overload", "recovery"].map((phase) => {
      const trials = runs.map((run) => run[phase]);
      return [
        phase,
        trials[0].clients,
        fmt(sum(trials, "ok")),
        fmt(sum(trials, "rejected")),
        mid(trials, "p99").toFixed(2),
      ];
    }),
    note: "At 96 clients most requests got an explicit 429. All 3,000 requests after the surge succeeded. Three local Locust runs against FastAPI, with 8 waiting slots and batches up to 4. Counts are pooled. Latency is the median run p99 for successful HTTP calls only. No public server traffic.",
  }),
  (report) => ({
    title: "Is a smaller model worth the misses?",
    columns: ["Model", "Hit@10", "Rare hit", "MiB", "p50 µs"],
    rows: Object.entries(report.models).map(([name, rows]) => [
      name,
      ((100 * mid(rows, "hits")) / report.cases).toFixed(1) + "%",
      ((100 * mid(rows, "tailHits")) / report.tailCases).toFixed(1) + "%",
      (mid(rows, "weightBytes") / 1048576).toFixed(2),
      fmt(mid(rows, "p50us")),
    ]),
    note: "EASE wins on 3,129 baskets. Rare covers 926 targets in the less frequent half of the training catalog. Weight memory excludes runtime overhead. Local CPU timings include ranking. Neural results show medians across three seeds. Extended uses five masks per basket per epoch and smaller initial item weights. 438 baskets lacked two catalog items. With empty context, popularity alone hit 122 times.",
  }),
  (sessions) => {
    const all = sessions.flatMap((s) => s.trials);
    return {
      title: "What does a full top ten cost?",
      columns: ["Catalog", "Batch", "p99 ms", "Lists/s", "MiB"],
      rows: [1024, 8192].flatMap((n) =>
        [1, 8, 32].map((b) => {
          const rows = all.filter((r) => r.n === n && r.batch === b);
          return [
            n === 1024 ? "EASE 1,024" : "Synthetic 8,192",
            b,
            mid(rows, "p99").toFixed(3),
            fmt(mid(rows, "rps")),
            (mid(rows, "peakBytes") / 1048576).toFixed(1),
          ];
        }),
      ),
      note:
        "Two T4 sessions. All " +
        fmt(sum(all, "requests")) +
        " ordered lists matched CPU results on generated inputs. Medians of six runs per setting. Timing includes input transfer, scoring, filtering, sorting and return to CPU. Peak allocated tensor memory is shown in MiB. Batches are already formed. These numbers exclude queueing and HTTP.",
    };
  },
];
const buttons = [...document.querySelectorAll("#lenses button")];
const box = document.querySelector("#findings");
const source = document.querySelector("#sourceData");
let current = 0;
async function show(index) {
  current = index;
  buttons.forEach((b, i) =>
    b.setAttribute("aria-pressed", String(i === index)),
  );
  source.href = "./src/" + files[index] + ".json";
  box.textContent = "Reading measurements…";
  try {
    const res = await fetch(source.href);
    if (!res.ok) throw Error();
    const data = await res.json();
    if (current !== index) return;
    const { title, columns, rows, note } = views[index](data);
    document.querySelector("#labTitle").textContent = title;
    const table = document.createElement("table");
    table.setAttribute("aria-label", title);
    for (const [i, values] of [columns, ...rows].entries()) {
      const tr = table.insertRow();
      values.forEach((v, j) => {
        const cell = document.createElement(i && j ? "td" : "th");
        if (!i || !j) cell.scope = i ? "row" : "col";
        cell.textContent = v;
        tr.append(cell);
      });
    }
    const p = document.createElement("p");
    p.textContent = note;
    box.replaceChildren(table, p);
  } catch {
    if (current === index)
      box.textContent =
        "Could not read this report. Select the experiment again to retry.";
  }
}
buttons.forEach((b, i) => (b.onclick = () => show(i)));
show(0);
