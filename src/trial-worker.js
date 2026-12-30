import { trialRun } from "./trials.js";
self.onmessage = async ({ data }) => {
  try {
    const result = await trialRun(
      data.mode,
      (progress) => self.postMessage({ progress }),
      data.production,
      data.csv,
    );
    self.postMessage({ result });
  } catch (e) {
    self.postMessage({ error: e.message });
  }
};
