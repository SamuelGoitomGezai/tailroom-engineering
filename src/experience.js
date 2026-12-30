import { loadModel, recommend } from "./model.js";
const $ = (id) => document.getElementById(id);
const percent = (v) => (v * 100).toFixed(2) + "%";
const fmt = (n) => n.toLocaleString("en-US");
const median = (arr) =>
  [...arr].sort((a, b) => a - b)[Math.floor(arr.length / 2)];
const btn = (text, click) => {
  const b = document.createElement("button");
  b.textContent = text;
  b.onclick = click;
  return b;
};

function basket(weights, catalog) {
  const select = $("catalog");
  select.replaceChildren(new Option("+ Add a product", ""));
  const products = catalog
    .map((x, id) => ({ ...x, id }))
    .sort((a, b) => a.name.localeCompare(b.name));
  for (const x of products)
    select.add(new Option(x.name + " · " + x.sku, String(x.id)));
  const presets = [[23], [41, 17], [7], [36], [3, 6], [184]];
  let idx = 0,
    ids = [...presets[0]];
  function render() {
    select.value = "";
    select.disabled = ids.length === 4;
    select.options[0].text = select.disabled
      ? "Basket full · remove an item"
      : "+ Add a product";
    for (const opt of select.options)
      opt.disabled = opt.value !== "" && ids.includes(+opt.value);
    $("picks").replaceChildren(
      ...ids.map((id) => {
        const b = btn(catalog[id].name + " ×", () => {
          ids = ids.filter((x) => x !== id);
          render();
        });
        b.setAttribute("aria-label", "Remove " + catalog[id].name);
        return b;
      }),
    );
    const ranked = ids.length ? recommend(weights, ids, 3) : [];
    $("scored").textContent = ids.length
      ? fmt(catalog.length - ids.length) + " ELIGIBLE"
      : "";
    $("suggest").replaceChildren(
      ...ranked.map(({ id }, i) => {
        const b = btn(catalog[id].name, () => {
          ids.push(id);
          render();
        });
        b.disabled = ids.length === 4;
        b.dataset.rank = "0" + (i + 1);
        return b;
      }),
    );
    if (!ids.length)
      $("suggest").textContent = "Choose a product to see recommendations.";
  }
  $("shuffle").onclick = () => {
    idx = (idx + 1) % presets.length;
    ids = [...presets[idx]];
    render();
  };
  select.onchange = () => {
    if (select.value !== "") {
      ids.push(+select.value);
      render();
    }
  };
  render();
}

function quality(r, modal) {
  const methods = [
    ["deployed", "Trained EASE"],
    ["cosine", "Item similarity"],
    ["popularity", "Most frequent"],
  ];
  $("bars").innerHTML =
    methods
      .map(([key, label]) => {
        const score = r.scores[key].hit10;
        return (
          '<div><div class="row"><span>' +
          label +
          "</span><b>" +
          percent(score) +
          '</b></div><div class="track"><div style="width:' +
          (score * 100) / 0.3 +
          '%"></div></div></div>'
        );
      })
      .join("") +
    '<div class="row axis"><span>0%</span><span>15%</span><span>30%</span></div>';
  $("gain").textContent =
    "+" +
    ((r.scores.deployed.hit10 - r.scores.cosine.hit10) * 100).toFixed(2) +
    " pp vs. similarity";
  $("count").textContent = fmt(r.test) + " test baskets";
  $("card").onclick = () =>
    modal(`<h2>Basket completion</h2>
  <p>Trained locally on the 1,024 most frequent product codes in the training period. This model learns which items go together across baskets. It uses no customer profiles.</p>
  <h3>Training and evaluation</h3>
  <p>${fmt(r.used)} of ${fmt(r.train)} cleaned baskets through September 2011 contained a catalog item. We chose λ = ${r.reg} from seven values using NDCG@10 on ${fmt(r.validation)} October baskets.</p>
  <p>In November–December, ${fmt(r.test)} of ${fmt(r.totalTest)} cleaned baskets had at least two catalog products. We hid one random product, showed up to four others and ranked every unseen catalog item. This tests completion, not future purchases.</p>
  <table><thead><tr><th>Method</th><th>Hit@10</th><th>NDCG@10</th></tr></thead><tbody>${[...methods, ["ease", "Before INT8"]].map(([key, name]) => "<tr><td>" + name + "</td><td>" + percent(r.scores[key].hit10) + "</td><td>" + r.scores[key].ndcg10.toFixed(4) + "</td></tr>").join("")}</tbody></table>
  <p>Hit@10 counts how often the hidden item appeared in the first ten results. NDCG rewards a higher rank. The paired 95% bootstrap interval for the hit-rate difference vs. cosine is +${(100 * r.liftCI[0]).toFixed(2)} to +${(100 * r.liftCI[1]).toFixed(2)} percentage points. Resampling assumes independent baskets. Repeat buyers can weaken that assumption.</p>
  <h3>Model and limits</h3>
  <p><a href="https://arxiv.org/abs/1905.03375">EASE</a> learns a regularized linear map with a zero diagonal. Column-wise INT8 compression reduces the weight download from 4 MiB to 1.004 MiB, then expands to float32 in memory. New products and out-of-catalog purchases are excluded. Historical UK gift sales may not generalize to other catalogs.</p>
  <p>Derived from Chen, D. (2015). <a href="https://doi.org/10.24432/C5BW33">Online Retail</a>, UCI Machine Learning Repository. <a href="https://creativecommons.org/licenses/by/4.0/">CC BY 4.0</a>. Cancellations and non-positive lines removed. Titles normalized and transactions grouped into baskets.</p>`);
}

function compare(reference, { modal, download, apply }) {
  const mine = {};
  let mode = "WebGPU",
    worker;
  const current = () => mine[mode] || reference[mode];
  const source = () => (mine[mode] ? "This device" : "Recorded on macOS");
  function render() {
    const { runs } = current();
    const medianP99 = (r) => median(r.measured.map((t) => t.p99));
    const max = Math.max(
      ...Object.values(runs).flatMap((r) => [
        r.synthetic.p99,
        r.calibrated.p99,
        medianP99(r),
      ]),
    );
    for (const m of ["CPU", "WebGPU"])
      $("show" + m).setAttribute("aria-pressed", m === mode);
    $("source").textContent =
      source() + " · median of " + runs.fifo.measured.length + " runs";
    const html = Object.entries(runs).map(([name, r]) => {
      const pairs = [
        ["Original simulation", r.synthetic.p99],
        ["Calibrated simulation", r.calibrated.p99],
        ["Measured", medianP99(r)],
      ];
      return (
        "<section><h3>" +
        (name === "fifo" ? "FIFO" : "Grouped by size") +
        "<span>P99 LATENCY</span></h3>" +
        pairs
          .map(
            ([label, v]) =>
              '<div class="bar"><span>' +
              label +
              '</span><div class="track"><div style="width:' +
              (100 * v) / max +
              '%"></div></div><b>' +
              v.toFixed(2) +
              " ms</b></div>",
          )
          .join("") +
        '<div class="runDetail">' +
        median(r.measured.map((x) => x.batches)) +
        " batches · " +
        median(r.measured.map((x) => x.late)) +
        " late · p99 range " +
        Math.min(...r.measured.map((x) => x.p99)).toFixed(2) +
        "–" +
        Math.max(...r.measured.map((x) => x.p99)).toFixed(2) +
        " ms</div></section>"
      );
    });
    $("compare").innerHTML = html.join("");
    const delta = medianP99(runs.grouped) - medianP99(runs.fifo);
    $("progress").textContent =
      Math.abs(delta) < 0.1
        ? "The two policies are within 0.1 ms on this device. Treat small gaps as timing noise."
        : (delta > 0
            ? "The original simulation favored grouping. On " + mode + ", FIFO"
            : "Grouping") +
          " measured " +
          Math.abs(delta).toFixed(2) +
          " ms faster at p99. " +
          (delta > 0 ? "More batches can mean more dispatch overhead." : "");
  }
  function busy(state) {
    for (const id of [
      "ownFile",
      "clearTrace",
      "useShift",
      "raceCPU",
      "raceGPU",
      "cpu",
      "gpu",
      "showCPU",
      "showWebGPU",
      "applyDevice",
      "saveDevice",
    ])
      $(id).disabled = state;
    $("device").setAttribute("aria-busy", state);
  }
  function stop(reason) {
    worker?.terminate();
    worker = null;
    busy(false);
    if (reason) $("progress").textContent = reason;
  }
  document.addEventListener("visibilitychange", () => {
    if (document.hidden && worker)
      stop(
        "Benchmark stopped while tab was hidden. Run again with this tab in view.",
      );
  });
  for (const choice of ["CPU", "WebGPU"]) {
    $("show" + choice).onclick = () => {
      mode = choice;
      render();
    };
    $(choice === "CPU" ? "cpu" : "gpu").onclick = () => {
      busy(true);
      $("progress").textContent = "Launching " + choice + "…";
      try {
        const w = new Worker(new URL("./worker.js", import.meta.url), {
          type: "module",
        });
        worker = w;
        w.onerror = () => {
          if (worker === w) stop("Worker failed. Reload and try CPU.");
        };
        w.onmessage = ({ data }) => {
          if (worker !== w) return;
          if (data.error) return stop(data.error);
          if (data.progress)
            $("progress").textContent =
              choice + " · " + data.progress + " · keep this tab visible";
          if (data.result) {
            mine[choice] = data.result;
            mode = choice;
            stop();
            render();
          }
        };
        w.postMessage({ mode: choice, repeats: 3 });
      } catch (e) {
        stop(e.message);
      }
    };
  }
  $("saveDevice").onclick = () =>
    download(
      "tailroom-" + mode + ".json",
      JSON.stringify(
        {
          timingNote:
            "Measured busy time sums timer ticks over individual batches. CPU work may be shorter than one timer tick, including totals rounded to zero. Use p99 for comparisons.",
          source: source(),
          browser: mine[mode] ? "visitor" : reference.browser,
          seed: 42,
          baseRate: 3600,
          budgetMs: 10,
          ...current(),
        },
        null,
        2,
      ),
      "application/json",
    );
  $("applyDevice").onclick = () => apply({ ...current(), source: source() });
  $("clear").onclick = () => apply(null);
  $("how").onclick = () =>
    modal(`<h2>One trace, three estimates</h2>
  <p>Both queues receive the same second half of seed 42's launch spike. We score 8, 32 or 128 synthetic candidates against four context products with the trained EASE weights. These are simulated arrivals, independent of your basket above and of the adjustable simulator.</p>
  <h3>Original simulation</h3><p>Each batch costs 0.32 ms plus 0.00105 ms per padded candidate. These are the original assumptions.</p>
  <h3>Calibrated simulation</h3><p>Replace the formula with a curve of median scorer timings for nine sizes from 8 to 2,048 rows. WebGPU timings include dispatch, key upload and readback with resident weights. CPU timings use JavaScript. This model omits scheduling jitter, input packing and result selection.</p>
  <h3>Measured replay</h3><p>A dedicated browser worker follows the same arrival clock. It waits for batches, packs candidates, executes actual scoring and finds the best eligible score. P99 includes queue time and browser overhead. The measurement excludes network traffic and initial model loading.</p>
  <p>Reference runs used ${reference.browser} on macOS arm64 in headless mode. Your runs use this browser. WebGPU can be software-backed. The order alternates between runs. Batch and late counts are medians. Raw downloads include each run's p99 and misses. CPU batch times can round to zero. We treat p99 differences below 0.1 ms as inconclusive. No production or GPU vendor performance claims.</p>`);
  render();
}

export async function initModel(api) {
  try {
    const json = async (path) => {
      const response = await fetch(new URL(path, import.meta.url));
      if (!response.ok) throw Error("Data missing");
      return response.json();
    };
    const [info, ref, weights] = await Promise.all([
      json("./basket.json"),
      json("./reference.json"),
      loadModel(),
    ]);
    basket(weights, info.catalog);
    quality(info.report, api.modal);
    compare(ref, api);
  } catch (e) {
    $("suggest").textContent = "Could not load model. Refresh to retry.";
    $("progress").textContent = e.message;
    for (const id of [
      "gpu",
      "raceCPU",
      "raceGPU",
      "cpu",
      "card",
      "how",
      "applyDevice",
      "saveDevice",
      "showCPU",
      "showWebGPU",
      "shuffle",
    ])
      $(id).disabled = true;
  }
}
