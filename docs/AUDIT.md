# What counts as a successful recommendation?

[Interactive lab](https://samuelgoitomgezai.github.io/tailroom-engineering/) · [Service](../serving/api.py) · [Tests](../serving/test_audit.py)

One request is one local HTTP POST to `/v1/recommend`. For example, `{"seen":[2,10,11]}` represents three products in a basket. The trained EASE model adds their weight rows, excludes seen items and ranks 1,024 candidates on CPU. A valid response contains ten ordered identifiers. Training, network transit over the internet and text generation are outside the measurement.

I wanted to know if a fast response for admitted work meant a reliable service for everyone. My first [closed-loop test](INFRA.md#load-and-recovery) rejected 10,234 of 17,280 requests. A client could immediately issue another request after a rejection. That made the number of arrivals per second depend on the service.

## Change the clock

[Open-loop client](../serving/open_loop.py) · [Pilot](../src/open-pilot.json) · [20 seconds](../src/open-run.json) · [60 seconds](../src/open-control.json)

I scheduled requests before receiving any responses. Each of three fresh processes received a two-second baseline of 400 scheduled requests, a replay of the first 4,800 Code gaps and three seconds with 600 recovery requests. Only the timing pattern comes from Azure. Seeded baskets have one to four distinct uniform IDs. A client computes expected results before timing with the same ranker. This detects transport and batching errors, while independent scoring is covered separately in the GPU trial.

| Replay duration | Planned | Client drops | HTTP 429 | Correct HTTP 200 | Correct within 10 ms |
|---|---:|---:|---:|---:|---:|
| 2 s pilot | 14,400 | 1,981 | 8,633 | 3,786 | 2,727 |
| 20 s | 14,400 | 0 | 573 | 13,827 | 13,626 |
| 60 s | 14,400 | 0 | 88 | 14,312 | 14,122 |

The table pools the replay phase only. At 20 seconds, 94.625% of scheduled calls met the illustrative 10 ms target. The slower replay reached 98.07%. Changing the duration changes offered load. Neither number is a capacity estimate. The pilot exceeded the client's 128 in-flight limit, so I kept it as a failed test. No retry or remote target is supported.

A late launch consumes the budget. Successful responses in the three 20-second runs had scheduled p99 values of 11.656, 36.885 and 7.235 ms. Launch p99 alone reached 10.853 ms in the second run. The 60-second control also had a run with 29.768 ms of launch p99. The client and server shared a developer machine with other activity. I cannot attribute those tails solely to inference. Next I would use a separate, clock-validated generator and repeat at a fixed rate.

The HTTP clock starts when the client task runs. The scheduled clock starts at the intended arrival. Both end after the response has been read and checked. The HTTP percentiles use nearest rank among successes. The deadline fraction counts every scheduled request, including drops.

## Probe the same request under load

[Probe client](../serving/probe.py) · [Individual observations](../src/probe.json)

In a separate experiment, a second client sent the same basket at 20 Hz alongside the 20-second replay. Each probe competes for a real queue slot. Each row records HTTP status, launch lag in ms and elapsed ms from the scheduled instant. Each run has 40 baseline, 400 loaded and 60 recovery probes. The probe client is sequential and a slow response can delay its next launch.

I required three consecutive half-second windows of ten correct on-time probes each, with no later miss through the three-second observation period. Confirmation time means the end of the third window. A null result means insufficient evidence in those three seconds. This tests responsiveness of one API path. [Flent RRUL](https://flent.org/tests.html) loads a network link and [Apple’s responsiveness measurement](https://developer.apple.com/videos/play/wwdc2021/10239/) concerns network round trips under load. This local experiment does not implement either network benchmark.

Of the fixed probes, 120/120 met the target before load, 1,193/1,200 during load and 180/180 afterwards. Two loaded probes received HTTP 429. All three runs passed the confirmation rule at its earliest possible point, 1.5 seconds. That is the resolution of the rule. The queue may have recovered earlier. Short bursts between probes can go unseen. The full request stream and the sparse probe have different denominators and ran separately.

## A separate GPU question

[CUDA runner](../scripts/full_rank.py) · [Raw nanoseconds](../src/t4-tail.json) · [Analysis](../scripts/tail_stats.py) · [Summary](../src/t4-stats.json)

The original batch-32 trial had 48 timings per seed. I ran 24 blocks of 512 preformed batches after 100 warmups on a Tesla T4. Each had 32 synthetic baskets from the 1,024-item catalog. All 393,216 top-ten lists agreed with the independent NumPy implementation including ties. I pooled 12,288 wall-clock measurements covering transfer, scoring, exclusion, stable sort and return to CPU.

Median was 0.266 ms and p99 was 0.440 ms. Resampling entire blocks with replacement 2,000 times (seed 471, linear percentile interpolation) gave an approximate 95% percentile interval of 0.410–0.457 ms for p99. This assumes blocks are exchangeable. Adjacent blocks may be correlated. One GPU allocation cannot establish cross-machine stability or which queue wins. CPU preparation separated the blocks. Queueing and HTTP are absent.

## Catch a change in the input

[Monitor](../serving/drift.py) · [Replay](../src/drift.json) · [Delayed quality](../src/quality.json)

I froze a reference from 13,783 training baskets with at least one in-catalog product. Sample up to four known products per basket without replacement, seed 471. Every 256 validated requests before admission, compare basket size (1–4) and product popularity by training rank (1–32, 33–128, 129–512, 513–1024). Each distance is half the sum of absolute differences between normalized bin shares. A value above 0.15 for the same feature in two consecutive windows raises a review flag. A normal window clears it. Grafana hides samples older than five minutes. Counts reset on restart. No raw IDs are retained by the monitor.

None of 20 full later windows triggered the rule. The last 168 baskets were incomplete. Two injected windows consisting of the same rare product raised the flag on window two. A baseline window cleared it. The threshold is illustrative. This catches a large engineered change and misses shifts inside bins and unknown products filtered before inference.

With delayed purchase labels, I replayed the frozen model against masked baskets. October was used in model selection. December covers only part of the month. Intervals below use a 95% Wilson approximation assuming independent baskets. Customer IDs were not retained, so repeated customers may violate this assumption.

| Month in 2011 | Eligible / cleaned | Hit@10 | Approximate interval |
|---|---:|---:|---:|
| October | 1,741 / 2,005 | 26.36% | 24.35–28.48% |
| November | 2,422 / 2,751 | 23.66% | 22.01–25.39% |
| December | 707 / 816 | 25.04% | 21.98–28.36% |

I would keep FIFO as the default and investigate client lag before changing the scheduler. The monthly numbers give no clear basis to retrain. An eventual deployment needs upstream coverage monitoring and a prospective test with fresh labels.

## Reproduce locally

From the repository root, use Python 3.12 on macOS or Linux. The first run downloads the hash-verified model when absent. These commands allocate no cloud compute.

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r serving/checks.txt
bash scripts/reproduce.sh verify
bash scripts/reproduce.sh replay
python -m serving.probe
```

The local files local-open.json and local-probe.json can be overwritten by reruns. The recordings in src remain intact. Choose `python -m serving.open_loop --seconds 60` for the control or `--seconds 2` for the pilot. The process fails on a client drop or incorrect response after saving diagnostics. Expect timing variation.

To rebuild the historical data, follow the download step in [Model quality](INFRA.md#model-quality) for data/retail.zip. Run `bash scripts/reproduce.sh data` on a fresh checkout. The script compares the generated drift and monthly reports byte for byte. Optional Docker checks are in [the stack guide](INFRA.md#verify-the-docker-verification).

On an already available T4 with PyTorch and NumPy, `python scripts/full_rank.py --tail` prints a TAIL_AUDIT JSON record. To check the archived measurements without a GPU, run `python -m scripts.tail_stats`. Compare distributions, never identical clock readings.

Data adapted under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) from [UCI Online Retail, D. Chen (2015)](https://doi.org/10.24432/C5BW33) and [Azure Public Dataset, Patel et al., Splitwise, ISCA 2024](https://github.com/Azure/AzurePublicDataset/blob/master/AzureLLMInferenceDataset2023.md). The [trace extract](../src/gaps.json) retains only interarrival gaps in 100 ns ticks, scaled on replay. The retail preparation excludes returns, removes duplicate products per basket and selects the top 1,024 products using training data only.
