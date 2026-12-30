import { loadModel, cpu, pack } from "./model.js";
import { dispatcher, replay, baseline, generate, split } from "./engine.js";

const shader = `
@group(0) @binding(0) var<storage,read> weights: array<f32>;
@group(0) @binding(1) var<storage,read> keys: array<u32>;
@group(0) @binding(2) var<storage,read_write> scores: array<f32>;
@compute @workgroup_size(64)
fn main(@builtin(global_invocation_id) pos: vec3u) {
  let key = keys[pos.x];
  let a = key >> 10u;
  let c = key & 1023u;
  var score = 0.0;
  for(var i=0u; i<4u; i++){
    score += weights[((a+i*23u)&1023u)*1024u+c];
  }
  scores[pos.x] = score;
}`;

async function gpuRunner(device, weights, keys, out) {
  const pipeline = await device.createComputePipelineAsync({
    layout: "auto",
    compute: {
      module: device.createShaderModule({ code: shader }),
      entryPoint: "main",
    },
  });
  const buffers = [weights, keys, out].map((a) =>
    device.createBuffer({
      size: a.byteLength,
      usage:
        GPUBufferUsage.STORAGE |
        GPUBufferUsage.COPY_DST |
        GPUBufferUsage.COPY_SRC,
    }),
  );
  device.queue.writeBuffer(buffers[0], 0, weights);
  const bind = device.createBindGroup({
    layout: pipeline.getBindGroupLayout(0),
    entries: buffers.map((buffer, binding) => ({
      binding,
      resource: { buffer },
    })),
  });
  const read = device.createBuffer({
    size: out.byteLength,
    usage: GPUBufferUsage.MAP_READ | GPUBufferUsage.COPY_DST,
  });
  return async (n) => {
    device.queue.writeBuffer(buffers[1], 0, keys, 0, n);
    const enc = device.createCommandEncoder();
    const pass = enc.beginComputePass();
    pass.setPipeline(pipeline);
    pass.setBindGroup(0, bind);
    pass.dispatchWorkgroups(Math.ceil(n / 64));
    pass.end();
    enc.copyBufferToBuffer(buffers[2], 0, read, 0, n * 4);
    device.queue.submit([enc.finish()]);
    await read.mapAsync(GPUMapMode.READ);
    out.set(new Float32Array(read.getMappedRange(), 0, n));
    read.unmap();
  };
}

export async function runner(mode, weights) {
  let device;
  const keys = new Uint32Array(2048),
    out = new Float32Array(2048);
  const chunk = Array.from({ length: 16 }, (_, id) => ({ id, size: 128 }));
  pack(chunk, 2048, keys);
  try {
    let run = (n) => cpu(weights, keys, out, n);
    if (mode === "WebGPU") {
      const adapter = await navigator.gpu?.requestAdapter();
      if (!adapter) throw Error("WebGPU unavailable here. Try CPU.");
      device = await adapter.requestDevice();
      run = await gpuRunner(device, weights, keys, out);
      const ref = new Float32Array(out.length);
      cpu(weights, keys, ref, out.length);
      await run(2048);
      if (!ref.every((x, i) => Math.abs(x - out[i]) < 1e-5))
        throw Error("GPU differs from CPU reference");
    }
    return { run, out, keys, close: () => device?.destroy() };
  } catch (err) {
    device?.destroy();
    throw err;
  }
}

export async function profileKernel({ run }, progress) {
  await run(2048);
  const raw = [];
  for (let k = 0; k < 9; k++) {
    const rows = 8 << k;
    progress(rows);
    const times = [];
    for (let j = 0; j < 7; j++) {
      let count = 0;
      const t = performance.now();
      do {
        await run(rows);
        count++;
      } while (performance.now() - t < 4 && count < 100000);
      times.push((performance.now() - t) / count);
    }
    times.sort((a, b) => a - b);
    if (!(times[3] > 0)) throw Error("Timer resolution too low");
    raw.push(times);
  }
  return { profile: raw.map((t) => t[3]), raw };
}

// Fixed open-loop arrivals. While idle, poll only inside the dedicated worker.
// A delayed worker must account for the elapsed queue time of all arrivals.
export async function live(
  trace,
  policy,
  deadline,
  kernel,
  now = () => performance.now(),
  verify,
) {
  const take = dispatcher(trace, policy),
    { run, keys, out } = kernel;
  let count = 0,
    late = 0,
    batches = 0,
    busy = 0,
    checksum = 0;
  const latencies = [];
  const start = now();
  while (count < trace.length) {
    const t = now() - start;
    if (t > 15000)
      throw Error("Replay took too long. Keep this tab visible and retry.");
    const { chunk, rows } = take(t);
    if (!chunk) continue;
    pack(chunk, rows, keys);
    await run(rows);
    const width = rows / chunk.length;
    for (let i = 0; i < chunk.length; i++) {
      let high = -Infinity;
      for (let j = 0; j < chunk[i].size; j++)
        high = Math.max(high, out[i * width + j]);
      if (!Number.isFinite(high)) throw Error("Invalid inference result");
      if (verify) verify(chunk[i], high);
      checksum += high;
    }
    const end = now() - start;
    busy += end - t;
    for (const r of chunk) {
      const latency = end - r.at;
      latencies.push(latency);
      if (latency > deadline) late++;
    }
    count += chunk.length;
    batches++;
  }
  latencies.sort((a, b) => a - b);
  return {
    n: count,
    p99: latencies[Math.ceil(0.99 * count) - 1],
    p50: latencies[Math.ceil(0.5 * count) - 1],
    busy,
    late,
    batches,
    checksum,
  };
}

function summary({ n, p99, p50, late, busy, batches }) {
  return { n, p99, p50, late, busy, batches: batches.length };
}

export async function experiment(mode, progress, repeats = 1) {
  const weights = await loadModel();
  const kernel = await runner(mode, weights);
  try {
    const timing = await profileKernel(kernel, (rows) =>
      progress("Calibrating " + rows + " rows"),
    );
    const [, held] = split(generate(42, "burst", 3600));
    const trace = held.map((r) => ({ ...r, at: r.at - held[0].at }));
    const policies = {
      fifo: baseline,
      grouped: { ...baseline, grouped: true },
    };
    const runs = {};
    for (const [name, p] of Object.entries(policies))
      runs[name] = {
        synthetic: summary(replay(trace, p, 10)),
        calibrated: summary(replay(trace, p, 10, timing.profile)),
        measured: [],
      };
    for (let i = 0; i < repeats; i++) {
      const order = Object.keys(policies);
      if (i % 2) order.reverse();
      for (const name of order) {
        progress("Replaying " + name + " · " + (i + 1) + "/" + repeats);
        runs[name].measured.push(await live(trace, policies[name], 10, kernel));
      }
      if (
        Math.abs(
          runs.fifo.measured[i].checksum - runs.grouped.measured[i].checksum,
        ) > 1e-5
      )
        throw Error("Policy output mismatch");
    }
    return { mode, model: "EASE INT8 v1", ...timing, runs };
  } finally {
    kernel.close();
  }
}
