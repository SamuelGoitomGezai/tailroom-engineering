# Do shorter queues deliver more recommendations on time?

[HTTP service](../serving/api.py) · [Experiment](../serving/network_lab.py) · [Analysis](../serving/network_report.py) · [Eight recordings](network/)

At 50 ms I would choose the 20-packet queue for this test. At 100 ms I would choose 80. The smaller queue cut the median by 37 ms, yet **82 fewer recommendations** arrived within 100 ms. The deadline changes the decision.

| RRUL queue | Median | p95 | p99 | Within 50 ms | Within 100 ms | Within 250 ms | HTTP timeouts |
|---|---:|---:|---:|---:|---:|---:|---:|
| 80 packets | 61.04 ms | 82.28 ms | 315.85 ms | 48/900 | 866/900 | 882/900 | 2 |
| 20 packets | 24.09 ms | 248.93 ms | 403.19 ms | 777/900 | 784/900 | 856/900 | 3 |

All three 80-packet runs beat all three 20-packet runs at 100 ms (290, 290, 286 versus 261, 253, 270 out of 300). The ordering persists when excluding the first and last two seconds of each loaded interval (644/660 versus 574/660). Every recommendation scheduled in the five seconds after load met 100 ms at both settings. That does not identify the instant a queue drained.

**Where did the long tail appear?** The fixed response also went from 77.84 to 241.45 ms at p95. In contrast, server wait p95 moved from 3.45 to 3.61 ms and worker p95 from 0.83 to 0.92 ms among completed predictions. The shared path deserves investigation first. We did not measure TCP retransmissions, and requests that timed out have no server timing in the client record. The measurements cannot isolate a single cause.

**Controls and throughput.** With no background load, 600/600 recommendations in the two central windows met 100 ms. Across all eight 25-second windows the client recorded 3,995 correct ordered lists and five model timeouts, plus 3,990 successful fixed responses and ten control timeouts. Under RRUL, mean TCP throughput per direction ranged from 18.38 to 18.71 Mbit/s at 80 packets and from 14.85 to 16.48 at 20. During the nominal load windows, 13 of 225 ICMP replies were missing at 80 packets and 29 of 225 at 20. ICMP gaps are not HTTP failures.

The largest full-run wall-clock shift was 569 ms, while the largest difference between the two offsets around the RRUL start was 0.0003 ms. Those offsets check local consistency, not absolute clock accuracy. Launch lag p95 was 2.88 ms at 80 packets and 3.20 ms at 20 during load. In the two idle controls, median launch lag exceeded 5 ms. The host itself can affect comparisons across runs.

## What crosses the link

A scheduled pair uses one synthetic basket of one to four distinct IDs. Both requests cross a virtual Ethernet link into the same single-worker FastAPI process.

* `POST /v1/recommend` validates the basket, updates the input monitor and queues a real EASE prediction on CPU. It ranks 1,024 items using the digest-checked model. The client checks all ten IDs in order. An independent scalar implementation in [the tests](../serving/test_network.py) checks the vectorized reference on all 600 generated baskets, including float32 rounding and tie order.
* `POST /lab/control` validates the same basket and returns a fixed ten-item list. It skips monitoring and scoring. Only the lab app exposes this route and the timing header. Production defaults keep the existing response contract.

Each arm uses its own persistent HTTP/1.1 pool of up to 32 connections. Launch order alternates. The fixed response can differ in byte length and TCP state. These differences and shared compute make the control an imperfect comparison. A difference of two p95s cannot measure network transit or model time.

The service measures **wait** from submission to dispatch, including batch formation, and **worker** from dispatch to return, including thread scheduling. All requests in a batch share its worker duration. The application capacity stays at 64 pending requests, batch size at most 16, batch wait 2 ms and internal timeout 150 ms. The packet limits apply to the network only.

## Protocol

One local Ubuntu 24.04 ARM64 VM, four virtual CPUs, Python 3.12.3, Flent 2.1.1 and netperf 2.7.0. Two network namespaces share a veth pair with no external route. Linux netem sets each direction to 20 Mbit/s, 5 ms delay and either 80 or 20 packets. Segmentation and receive offloading are disabled on the virtual pair. During [RRUL](https://flent.org/tests.html) four TCP streams run each way alongside latency probes. Idle runs include HTTP traffic only. The earlier Apple RPM loopback check uses a different path and is excluded.

The run order was idle 80, RRUL 80/20, 20/80, 80/20, idle 20. Each run schedules 600 pairs at 20 pairs/s independent of earlier completions, after warm-up. The recording retains exactly 500 pairs whose planned times fall in a 25-second window. The other probes are padding for startup and shutdown. The middle 15 seconds start at second five. Idle windows start two seconds after the schedule begins. RRUL windows start at Flent T0, so the seeded sequence can start at a different basket. Each arm contributes 300 planned requests per middle window.

**Time and failures.** Client duration starts at the planned time and ends after checking the response. It includes late launches. The HTTP timeout is one second from request initiation. There are no application retries. Only correct responses contribute to latency percentiles, using nearest rank for p95 and p99. Every planned request in the selected window counts towards deadline compliance. Errors, timeouts and incorrect lists miss all deadlines. The thresholds are illustrative budgets chosen before the experiment. They are independent of the earlier 10 ms loopback exercise.

**Clock check.** The initial idle pilot failed a wall-clock sanity check and was discarded. The VM adjusts wall time during a run. All HTTP durations, dispatch timings and phase offsets use monotonic clocks. To locate Flent T0, the collector brackets it with adjacent wall and monotonic samples, rejecting ambiguous brackets, sampling gaps over 250 ms or local offsets disagreeing by over 10 ms. The archive includes the absolute change in wall-to-monotonic offset across each trial and the local disagreement at T0. Phase boundaries describe the intended traffic schedule. A separate 7–18 second window checks sensitivity to the transitions.

## Reproduce

From the repository root, use the [Python environment and model](../README.md#run-the-api-experiment). The archive can be inspected offline.

```sh
python -m pytest -q serving/test_network.py
python -m serving.network_report
python -m scripts.network_view > local-network.html
```

Open the HTML locally. Change the deadline, compare the idle controls, and inspect each repeat. The file embeds only the validated recordings. Each gzip file contains one JSON document. File zero is the first run. Times are in milliseconds. The scheduled index for pair i is `first + i`. Status 200 means the ordered list passed validation. The files store outcomes and durations, excluding individual baskets and response bodies.

For fresh measurements, use a disposable Ubuntu VM with sudo, Python 3.12, an activated virtual environment, the model and dependencies above. Install iproute2, ethtool, curl, netperf, fping, irtt and flent. Run as an ordinary user. The script uses sudo for the temporary network namespaces, drops privileges for the servers and client, and removes both namespaces on exit. It never accepts an external test address. Allow about five minutes.

```sh
bash scripts/network_lab.sh
# Use the output directory printed by the script.
python -m serving.network_report "$RUN_DIRECTORY"
python -m scripts.network_view "$RUN_DIRECTORY" > local-network.html
```

One host runs both endpoints and the background flows. Runs share a kernel and vary in scheduling, connection state and packet loss. Three repeats per queue provide a check on consistency. They cannot establish a production service level, real-user impact or the best queue discipline. The [follow-up with two virtual machines](TCP.md) measures per-connection retransmissions and tests where to place the queue. Run order remains a limitation.
