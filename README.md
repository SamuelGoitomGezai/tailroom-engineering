# Tailroom Engineering

[Try the interactive demo](https://samuelgoitomgezai.github.io/tailroom-engineering/#experiments) · [Architecture and reproduction guide](docs/INFRA.md) · [Exercises](docs/INTERVIEW.md)

[Case study · What counts as a successful recommendation?](docs/AUDIT.md) · [Network experiment · Can a faster median hide more missed deadlines?](docs/NETWORK.md)

A fast response can hide rejected work. In a 20-second replay repeated three times, 13,626 of 14,400 scheduled recommendations were correct and on time. The original two-second pilot dropped 1,981 requests at the client. Both recordings are included.

After installing the dependencies below, run `bash scripts/reproduce.sh verify` to check the archived measurements offline with a local model. Use `bash scripts/reproduce.sh replay` to launch a new, bounded local experiment.

| Question | Measured result | Inspect |
| --- | --- | --- |
| Does it recover from overload? | 10,234 of 17,280 surge requests rejected, then 3,000 of 3,000 served | [Locust](serving/load.py) · [Results](src/service-run.json) |
| Is neural retrieval worth it here? | EASE hit 750 of 3,129 hidden items. Extended two-tower hit 554 at median, with 87% less weight memory. | [Training](scripts/challengers.py) · [Results](src/challengers.json) |
| Are GPU recommendations correct? | 55,296 lists including replays matched CPU top ten in two T4 sessions. | [CUDA](scripts/full_rank.py) · [Results](src/full-rank.json) |

### Trace a slow recommendation

The [two-VM TCP experiment](docs/TCP.md) pairs every response with counters from both ends of its connection. [Compare queue placement](scripts/tcp_report.py) or run `python -m scripts.tcp_report` on the archived data. To explore the earlier RRUL trial locally, run `python -m scripts.network_view > local-network.html` and open the file.

## Run the API experiment

Use Python 3.12. The only model download is the 1 MiB EASE artifact served by the demo. Its digest is verified before use.

```sh
git clone https://github.com/SamuelGoitomGezai/tailroom-engineering.git
cd tailroom-engineering
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r serving/checks.txt
python scripts/fetch_model.py
python -m pytest -q serving
python serving/experiment.py
```

The last command runs a local API and load generator three times. Compare local-service.json with the [recording](src/service-run.json). Exact timing depends on hardware. For a manual request, Docker Compose, Grafana, model training and GPU measurements see the [guide](docs/INFRA.md).

## Verify the monitoring stack

With Docker Compose v2 installed, run `bash scripts/verify_stack.sh`. The check compares 512 ordered responses against a known top ten and verifies that [all six Grafana queries](docs/INFRA.md#reproduce-the-docker-verification) return live data. It runs locally and removes its disposable stack on exit.

## Scope

This standalone example includes the serving worker, experiments, tests and recordings. Browser code and feedback storage are separate. The HTTP tests run on loopback or an isolated virtual link. GPU measurements time preformed batches. The two throughput figures answer different questions. The 8,192-item matrix is synthetic.

**Can you reproduce it?** Open an issue with your revision, OS, Python version, commands and aggregate counts. Remove identifiers, files, traces and credentials. If you only have a minute, [try Code traffic at 0.05 and 0.10 ms](https://samuelgoitomgezai.github.io/tailroom-engineering/#decision) and [rate the explanation](https://samuelgoitomgezai.github.io/tailroom-engineering/#feedback).

Data derived from Chen, D. (2015), [Online Retail](https://doi.org/10.24432/C5BW33), UCI Machine Learning Repository, [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Processing and limitations are documented in the guide.
