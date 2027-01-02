# Why did some recommendations take over 100 ms?

[Collector](../serving/tcp_trial.py) · [Analysis](../scripts/tcp_report.py) · [Paired observations](tcp.json.gz) · [Earlier RRUL experiment](NETWORK.md)

**Investigate packet delivery before spending money on faster inference.** With a downstream bridge, all 127 recommendations that took over 100 ms coincided with retransmissions. The same was true of 122 slow fixed responses that skipped inference. Among those 127 recommendations the median response took 248 ms. The maximum measured batch wait plus worker time was 3.41 ms or less. Launch lag was under 5.5 ms. Neither interval accounts for the delay.

There is an important counterexample. With the queue directly on the endpoint, 48 of 89 slow recommendations had no recorded retransmission. The results do not establish a single explanation for every late response. In particular, they cannot identify individual stalls in the original single-VM recording.

### Bidirectional load, three repeats per setting

| Queue location | Packets | Median ms | p95 ms | Over 100 ms | Of those, with retransmissions | Client / server retransmitted segments |
|---|---:|---:|---:|---:|---:|---:|
| Direct | 20 | 24.0 | 242.5 | 71/600 | 33/71 | 32 / 60 |
| Direct | 80 | 63.5 | 79.8 | 18/600 | 8/18 | 7 / 202 |
| Bridge | 20 | 18.2 | 250.1 | 111/600 | 111/111 | 42 / 236 |
| Bridge | 80 | 41.9 | 54.0 | 16/600 | 16/16 | 8 / 143 |

In the bridge trials the 20-packet queue missed the deadline 37, 42 and 32 times per 200 recommendations, versus 4, 10 and 2 for the 80-packet queue. The smaller setting has a faster median in both placements. **Using retransmissions alone as an alert would be misleading.** In the bridge trials 239 of 366 recommendations with a retransmission still met 100 ms. All 834 without a recorded retransmission met it.

### Controlled loss without competing traffic

| Placement | No injected loss | 6% client egress loss | 6% server egress loss |
|---|---:|---:|---:|
| Direct, over 100 ms | 0/400 | 13/200 | 13/200 |
| Bridge, over 100 ms | 0/400 | 14/200 | 15/200 |

The idle column pools both queue limits. All 55 late recommendations in the four loss trials had retransmissions. We can reproduce a long tail with packet loss alone, although a particular retransmission might be a symptom of delayed acknowledgement. A useful next test for the 48 unexplained cases would pair local queue-drop events with send attempts and ACK timing.

The archive covers 20 runs, 4,000 correct ordered predictions and 4,000 fixed responses. The comparison counts each request once. All analysis uses local measurements, with no production traffic. The first runner stopped at the log-copy step after the last trial. We retrieved the complete server log separately and verified that its first 4,000 entries matched the original export. The join requires 8,000 unique pairs of endpoint measurements.

## How the two machines work

Two local Ubuntu 24.04 arm64 guests each had three virtual CPUs, 4 GiB memory, a Linux kernel and a TCP stack. They shared one physical Mac. A point-to-point VXLAN on a private Lima user-v2 network carried a /30 subnet with no default route inside the endpoint namespaces. Nothing in this experiment targets a public service. No user baskets were involved.

One machine ran the existing Tailroom EASE CPU model under Uvicorn. The other replayed the first 200 seeded baskets from the earlier experiment at 20 pairs per second. Each pair contained one ranked list and one fixed response. Each arm used 40 preconnected HTTP/1.1 sockets, one request at a time per socket. Launch order alternated. Scheduled latency includes late launches, HTTP processing and ordered-list validation. Connection setup is outside the measurement. A malformed response, wrong ranking, incomplete flow, missing counter or probe exceeding its 1.8 s safety timeout invalidates the run. All scheduled observations must be present to build the archive.

The 20 Mbit/s rate and 5 ms delay per direction match the earlier nominal link. Here iperf3 3.16 runs four TCP streams each way for 14 seconds. Probes are scheduled in seconds 2 through 12. The client checks all eight flows delivered bytes. This is a different workload from Flent RRUL. The number of connections, kernel placement and arrival times changed. Do not join these observations to the earlier requests.

We repeated one sequence with two placements of the Linux netem queue. In **direct**, the qdisc sits on the sending guest's endpoint interface. In **bridge**, each guest has an extra veth hop to an unnumbered Linux bridge. The same qdisc then sits on its outgoing VXLAN interface, downstream of the local TCP socket. The extra hop and machine scheduling can themselves affect latency. The placements ran in order, not randomized.

Within each placement the sequence was idle 80, loaded 20/80, 80/20, 20/80, 6% random client-side loss only, 6% random server-side loss only, idle 20. The loss trials use an 80-packet queue and no iperf traffic. Each affects all outgoing packets in one direction, including ACKs. Each direction has one loss trial per placement. Loss is stochastic.

## What counts as a retransmission

Both ends read the Linux TCP_INFO cumulative segment counter on the individual HTTP socket. No machine-wide totals or iperf retransmissions enter the HTTP counts. The request ID joins the socket observations without comparing wall clocks between guests.

* The client samples immediately before sending the request and again when it reads and checks the response.
* The server samples on entering the ASGI request and after the response has left the write buffer and no segments remain unacknowledged. The interval can extend beyond delivery. A lost or delayed ACK can trigger a retransmission **after** a fast response. Server counts alone cannot prove that delivery was slow.
* An observation is positive when either delta is above zero. Several retransmitted segments still count as a single affected request. A zero means the socket counter did not advance within the measured interval. It does not guarantee the absence of local drops or stalls.

The compressed archive contains 20 runs in order. IDs encode run, basket index and arm (m for model, c for control). Fields tx and rx count client and server retransmitted segments respectively. Times are in milliseconds. The wait field includes batch formation. Worker includes thread dispatch. Times are rounded to 0.001 ms for deadline classification. Each run's flows array contains the iperf receiver rates in Mbit/s. No packet payloads, machine names or credentials are stored.

## Reproduce offline

Run these commands in the [test environment](../README.md#run-the-api-experiment).

```sh
python -m scripts.tcp_report
python -m pytest -q serving/test_tcp.py
```

## Collect fresh measurements

Use two disposable Linux guests named tr-client and tr-server on an isolated Lima user-v2 subnet (192.168.104.0/24). The collection scripts require iproute2, ethtool, iperf3, Python 3.12, sudo and a non-root account. The HTTP protocol hook uses the pinned Uvicorn version. Put the checkout with verified src/basket.bin at /tmp/app on both machines. Install serving/requirements.txt and aiohttp==3.14.5 in /tmp/env. From /tmp/app on each guest run the link script with the guest's actual private IPv4 address first and its peer second. The original pair used the following addresses.

```sh
# Client only
sudo bash scripts/tcp_link.sh client 192.168.104.1 192.168.104.3
# Server only
sudo bash scripts/tcp_link.sh server 192.168.104.3 192.168.104.1
sudo ip netns exec tailpair runuser -u "$(id -un)" -- iperf3 -s -B 192.0.2.2 -D
sudo ip netns exec tailpair runuser -u "$(id -un)" -- /tmp/env/bin/python -m serving.tcp_trial server > /tmp/server.dat
```

Leave the server running. In a fresh local checkout on the host, with both guest names visible to limactl, run the following sequence.

```sh
set -eo pipefail
bash scripts/tcp_runs.sh direct
for side in client server; do
    limactl shell --workdir=/tmp/app "tr-$side" sudo bash scripts/tcp_bridge.sh "$side"
done
bash scripts/tcp_runs.sh bridge
python -m scripts.tcp_report local-tcp | gzip -n > local-tcp/paired.json.gz
```

Use a fresh server log per full series. Stop and remove the two disposable guests afterwards. The experiment does not change the normal API or its container image. Network conditions and timing will vary.
