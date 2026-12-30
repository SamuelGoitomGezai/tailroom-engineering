import { experiment } from "./bench.js";
self.onmessage = async ({ data: { mode, repeats } }) => {
  try {
    const result = await experiment(
      mode,
      (progress) => self.postMessage({ progress }),
      repeats,
    );
    self.postMessage({ result });
  } catch (e) {
    self.postMessage({ error: e.message });
  }
};
