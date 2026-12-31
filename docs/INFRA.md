# Tailroom · inference under pressure

[Interactive lab](https://samuelgoitomgezai.github.io/tailroom-engineering/#experiments) · [API](../serving/api.py) · [Experiments](../serving/experiment.py) · [Practice](INTERVIEW.md)

**What happens when the queue fills?** Across three local runs the service accepted 7,046 of 17,280 surge requests and rejected the rest immediately at admission. It served all 3,000 subsequent calls. Reporting latency without those 10,234 rejections would hide the main result.

```mermaid
flowchart LR
  L[Locust or client] --> H[FastAPI validation]
  H --> Q[Bounded FIFO]
  Q -->|Full| R[429 and Retry-After]
  Q --> B[Wait limit or batch limit]
  B --> M[CPU EASE]
  M --> T[Mask seen and stable top 10]
  T --> L
  H --> P[Prometheus metrics]
  P --> G[Grafana]
```

## Run on your machine

Use Python 3.12 from the repository root. No paid service, API key or GPU is required for the HTTP experiment.

```sh
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r serving/checks.txt
python scripts/fetch_model.py
python -m pytest -q serving
python serving/experiment.py
python -m uvicorn serving.api:app --host 127.0.0.1 --port 8000 --no-access-log
```

Use a second terminal for a request. The integers are training catalog indices, ordered by decreasing training frequency. Send one to four distinct items.

```sh
curl -fsS localhost:8000/ready
curl -fsS localhost:8000/v1/recommend -H 'Content-Type: application/json' -d '{"seen":[2,10,11]}'
curl -fsS localhost:8000/metrics
```

Expected order is 19, 8, 17, 4, 3, 22, 23, 27, 30, 0. Model bytes are checked against a pinned SHA-256. A corrupt model blocks startup. Invalid inputs receive 422. Timeouts receive 504. A model error returns 503. Failed batches release their waiters. The request deadline cannot interrupt a running native thread.

See the [independent arrival and drift study](AUDIT.md) for the follow-up experiments.

## Load and recovery

[Recorded run](../src/service-run.json). The experiment starts three fresh processes on port 18741, warms each with four clients and uses a fixed basket for deterministic checking. Each closed-loop Locust client issues a new request only after its last response. An eight-slot queue feeds one worker, with batch cap four, 2 ms coalescing and 500 ms timeout. The unconfigured API defaults to 64 slots, 16 rows, 2 ms and 150 ms. Counts below pool the runs. Latency is the median of three per-run successful HTTP p99s, measured by the client.

| Phase | Clients | Served | HTTP 429 | Other failures | p99 ms |
| --- | ---: | ---: | ---: | ---: | ---: |
| Steady | 4 | 3,000 | 0 | 0 | 1.88 |
| Surge | 96 | 7,046 | 10,234 | 0 | 75.60 |
| Recovery | 4 | 3,000 | 0 | 0 | 1.77 |

The experiment writes local-service.json. It fails on unexpected responses, missing overload or failed recovery. Local loopback and a shared client/server machine limit generalization. Faster rejections increase offered traffic. Test independent arrivals, multiple payloads and sustained overload before setting an SLO. This is a single-process lab with no authentication, durable queue, autoscaling or fault isolation. Keep it on loopback. The public site runs browser inference and displays recordings. It does not expose this Python service.

## Optional monitoring

Stop the standalone API before starting Compose. Run `GRAFANA_PASSWORD="$(openssl rand -hex 24)" docker compose up --build` from the root. Open [Grafana](http://localhost:3000/d/tailroom) or [Prometheus](http://localhost:9090) on the same computer. Stop with `GRAFANA_PASSWORD=unused docker compose down`. The Compose service uses the experiment limits. To generate a short series run the following while it is up.

```sh
seq 1000 | xargs -P 8 -I X curl -s -o /dev/null localhost:8000/v1/recommend -H 'Content-Type: application/json' -d '{"seen":[2,10,11]}'
```

The dashboard displays outcomes, approximate service p99, sampled queue depth average batch size, input distribution changes and a persistent shift indicator. A one-second scrape misses short spikes. Successful service duration excludes HTTP and includes queueing. The automated checks parse the Compose and provisioning files, parse each PromQL expression and check the API metrics. Run the live checks below to test actual ingestion and all six panel queries.

### Reproduce the Docker verification

From the root of a clean checkout with Docker Compose v2, Python 3 and Bash, leave ports 8000, 9090 and 3000 free. Run this command on a local Docker engine.

```sh
bash scripts/verify_stack.sh
```

The script fetches the published model if missing, creates a random project name and temporary Grafana password, and starts an isolated stack. It checks the Prometheus configuration with promtool and verifies the served model digest. All 512 HTTP responses must match the frozen ordered top ten. The success counter queried through Grafana must increase from one to thirteen. The remaining requests complete two drift windows and must trigger the alert. All six live queries must match the provisioned dashboard and return finite values. Zero sampled queue depth is valid. A zero request rate, batch size or latency fails the test. The exit trap removes this project's containers, volumes, network and locally built image. Downloaded base layers and the verified model may remain cached.

The reference run used Ubuntu 24.04 on ARM64, Docker Engine 29.1.3 and Compose 2.40.3. This test covers the dashboard API and data source. Browser layout and sustained load are separate checks. To exercise negative cases such as a missing panel or a nonfinite result, run `python -m pytest -q serving` with the check dependencies installed.

The hosted workflow is manual. Account billing blocked the original GitHub runner before startup. Local verification is recorded separately on the tested commit. Reviewers can reproduce the same command without a GitHub runner.

## GPU ranking

[CUDA script](../scripts/full_rank.py) · [Two recordings](../src/full-rank.json). Run `python scripts/full_rank.py` only on an already available GPU with CUDA PyTorch and NumPy. The model comes from the public demo. Each run aborts on any mismatch with an independent NumPy ranking. The larger matrix is random and tests scaling only.

| Catalog | Batch | Median batch p99 ms | Lists/s | Peak tensor MiB |
| --- | ---: | ---: | ---: | ---: |
| EASE 1,024 | 1 | 0.603 | 3,046 | 4.0 |
| EASE 1,024 | 32 | 0.429 | 100,436 | 5.0 |
| Synthetic 8,192 | 32 | 0.658 | 55,218 | 274.1 |

Two separately allocated Colab Tesla T4 sessions each used three seeds and rotated batch sizes 1, 8 and 32. The same inputs repeat across sizes and sessions. All 55,296 output lists matched the CPU in order. This count includes repeats. It represents 9,216 input rows across the two catalogs before replay. Physical device independence is unknown. The clock includes transfer, scoring, masking, stable sort and return to CPU for a preformed batch. At size 32 each trial has only 48 timed batches, so p99 is noisy. A separate four-second steady loop on the synthetic matrix yielded whole-device median utilization of 70.5% and 72.5%. These coarse samples do not measure kernel occupancy. This test does not establish a win for the adaptive scheduler.

## Model quality

[Training code](../scripts/challengers.py) · [Results including all seeds](../src/challengers.json). Use the same Python environment. Training uses CPU PyTorch. The dataset stays local. Save the original report before rerunning if comparing timings.

```sh
mkdir -p data
curl -fL https://archive.ics.uci.edu/static/public/352/online+retail.zip -o data/retail.zip
python scripts/prepare.py
python -m pip install torch==2.16.0
python scripts/challengers.py
```

Train before October 2011, select the epoch by October NDCG@10, evaluate on November–December. The test mask is hash-pinned. Two-tower uses pooled context embeddings and a linear projection. MLP adds a hidden GELU layer. Both score all 1,024 items and train with cross entropy. Extended variants use five masks per basket per epoch and smaller initial item weights. These were added after inspecting the first results. Treat the comparison as exploratory and validate future choices on a fresh split. Each neural column summary is a median over three seeds. EASE is one frozen quantized model expanded at startup.

| Model | Hit@10 / 3,129 | Tail hits / 926 | NDCG@10 | Weight MiB | CPU p50 µs |
| --- | ---: | ---: | ---: | ---: | ---: |
| EASE | 750 | 172 | 0.143 | 4.00 | 79 |
| Two-tower extended | 554 | 98 | 0.102 | 0.52 | 82 |
| MLP extended | 527 | 89 | 0.095 | 0.56 | 249 |

Tail means the least frequent half of catalog IDs by training frequency. Empty context falls back to global popularity offline, hitting 122 of 3,129. The API rejects empty inputs. There were 438 excluded baskets with fewer than two catalog items and 5,725 item occurrences absent from training. None of these models recommends unseen IDs. CPU p50 covers packing through ranking for 500 single queries after 50 warmups. Timing on one shared machine is descriptive. EASE trades quadratic memory for accuracy here. Compare a higher-capacity retriever and a fresh test window before generalizing.

Data derived from Chen, D. (2015), [Online Retail](https://doi.org/10.24432/C5BW33), UCI Machine Learning Repository, [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Transformations include positive sale filtering, basket deduplication, temporal splitting, top-catalog selection, model fitting and quantization.
