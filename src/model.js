export const N = 1024;
export function unpack(buffer) {
  if (buffer.byteLength !== 4 * N + N * N) throw Error("Unexpected model size");
  const scale = new Float32Array(buffer, 0, N),
    codes = new Int8Array(buffer, 4 * N);
  if (!scale.every((v) => Number.isFinite(v) && v > 0))
    throw Error("Invalid scales");
  return Float32Array.from(codes, (q, i) => q * scale[i % N]);
}

export async function loadModel() {
  const res = await fetch(new URL("./basket.bin", import.meta.url));
  if (!res.ok) throw Error("Model download failed");
  return unpack(await res.arrayBuffer());
}

export function recommend(weights, ids, k = 10) {
  if (
    ids.length < 1 ||
    ids.length > 4 ||
    new Set(ids).size !== ids.length ||
    ids.some((i) => !Number.isInteger(i) || i < 0 || i >= N)
  )
    throw Error("Choose one to four distinct products.");
  const scores = new Float32Array(N);
  for (const id of ids)
    for (let j = 0; j < N; j++) scores[j] += weights[id * N + j];
  return Array.from(scores, (value, id) => ({ value, id }))
    .filter((x) => !ids.includes(x.id))
    .sort((a, b) => b.value - a.value || a.id - b.id)
    .slice(0, k);
}

// A deterministic four-item context per request. Candidate IDs cannot overlap
// with the context. One packed integer holds both input and target offsets.
export function pack(chunk, rows, keys) {
  const width = rows / chunk.length;
  for (let i = 0; i < chunk.length; i++) {
    const a = (chunk[i].id * 137) & 1023;
    for (let j = 0; j < width; j++)
      keys[i * width + j] = (a << 10) | ((a + 300 + j) & 1023);
  }
}

export function cpu(w, keys, out, n) {
  for (let i = 0; i < n; i++) {
    const a = keys[i] >>> 10,
      c = keys[i] & 1023;
    out[i] =
      w[a * 1024 + c] +
      w[((a + 23) & 1023) * 1024 + c] +
      w[((a + 46) & 1023) * 1024 + c] +
      w[((a + 69) & 1023) * 1024 + c];
  }
}
