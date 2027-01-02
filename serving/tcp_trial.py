"""Run ONLY inside tailpair on disposable Linux guests. No external targets."""

import asyncio
import json
import socket
import struct
import sys
from time import monotonic

import uvicorn
from uvicorn.protocols.http.h11_impl import H11Protocol

from serving.network_lab import GOLD, HZ, LAB, cases, timings

SERVER = "192.0.2.2"
LANES = 40
COUNT = 200


def tcp_info(sock):
    # Linux UAPI struct tcp_info: unacked segments and total retransmissions.
    buf = sock.getsockopt(socket.IPPROTO_TCP, socket.TCP_INFO, 104)
    return struct.unpack_from("=I72xI", buf, 24)


class ObservedHTTP(H11Protocol):
    """One request in flight per connection, with no HTTP pipelining."""

    def connection_made(self, transport):
        super().connection_made(transport)
        sock = transport.get_extra_info("socket")
        original = self.app

        async def observed(scope, receive, send):
            token = dict(scope["headers"])[b"x-sample"].decode("ascii")
            pending, before = tcp_info(sock)
            await original(scope, receive, send)
            # ASGI has written the body. Sample again after acknowledgement.
            deadline = monotonic() + 1.4
            after = None
            while monotonic() < deadline and not transport.is_closing():
                outstanding, total = tcp_info(sock)
                if not outstanding and not transport.get_write_buffer_size():
                    if not pending and total >= before:
                        after = total - before
                    break
                await asyncio.sleep(0.002)
            print(json.dumps([token, after]), flush=True)

        self.app = observed


async def connect():
    reader, writer = await asyncio.wait_for(asyncio.open_connection(SERVER, 8000), 20)
    return reader, writer


async def issue(pair, due, token, row, expected, real):
    reader, writer = pair
    sock = writer.get_extra_info("socket")
    body = json.dumps({"seen": row}).encode()
    path = "/v1/recommend" if real else "/lab/control"
    msg = (
        f"POST {path} HTTP/1.1\r\nHost: {SERVER}\r\nX-Sample: {token}\r\n"
        f"Content-Type: application/json\r\nContent-Length: {len(body)}\r\n\r\n"
    ).encode() + body
    pending, before = tcp_info(sock)
    lag = monotonic() - due
    writer.write(msg)
    await writer.drain()
    headers = (
        (await reader.readuntil(b"\r\n\r\n")).decode("ascii").strip().split("\r\n")
    )
    if headers[0].split()[1] != "200":
        raise RuntimeError(headers[0])
    fields = {k.lower(): v.strip() for k, v in (h.split(":", 1) for h in headers[1:])}
    answer = json.loads(await reader.readexactly(int(fields["content-length"])))[
        "top10"
    ]
    if answer != expected or not all(type(v) is int for v in answer):
        raise ValueError("Ranking mismatch")
    server = timings(fields["server-timing"]) if real else {}
    duration = monotonic() - due
    outstanding, after = tcp_info(sock)
    if pending or outstanding or after < before:
        raise RuntimeError("Unclean request boundary")
    return {
        "id": token,
        "ms": round(1000 * duration, 3),
        "lag": round(1000 * lag, 3),
        "tx": after - before,
        **server,
    }


async def run(label, load):
    plan = cases()[:COUNT]
    conns = []
    # Open in small waves so connection setup cannot fill the short queue.
    for _ in range(2 * LANES // 4):
        conns.extend(await asyncio.gather(*(connect() for _ in range(4))))
    await asyncio.sleep(0.5)
    if load:
        proc = await asyncio.create_subprocess_exec(
            "iperf3",
            "-c",
            SERVER,
            "--bidir",
            "-P",
            "4",
            "-t",
            "14",
            "-J",
            stdout=asyncio.subprocess.PIPE,
        )
        result = asyncio.create_task(proc.communicate())
    t0 = monotonic() + 2
    tasks = []
    in_flight = {}
    for i, (row, truth) in enumerate(plan):
        due = t0 + i / HZ
        await asyncio.sleep(max(0, due - monotonic()))
        for real in (False, True) if i % 2 else (True, False):
            lane = 2 * (i % LANES) + int(real)
            if lane in in_flight and not in_flight[lane].done():
                raise RuntimeError("Probe exceeded lane budget")
            token = f"{label}-{i}-{'m' if real else 'c'}"
            call = issue(conns[lane], due, token, row, truth if real else GOLD, real)
            in_flight[lane] = asyncio.create_task(asyncio.wait_for(call, 1.8))
            tasks.append(in_flight[lane])
    records = await asyncio.gather(*tasks)
    await asyncio.sleep(1.5)
    for _, writer in conns:
        writer.close()
    background = []
    if load:
        output, _ = await result
        summary = json.loads(output)
        if proc.returncode or "error" in summary:
            raise RuntimeError(summary.get("error", "iperf3 failed"))
        for stream in summary["end"]["streams"]:
            background.append(round(stream["receiver"]["bits_per_second"] / 1e6, 4))
        if len(background) != 8 or min(background) <= 0:
            raise RuntimeError("Incomplete background streams")
    return {"flows": background, "records": records}


if __name__ == "__main__":
    if sys.argv[1:] == ["server"]:
        uvicorn.run(
            LAB,
            host=SERVER,
            port=8000,
            http=ObservedHTTP,
            timeout_keep_alive=90,
            access_log=False,
            proxy_headers=False,
        )
    else:
        label, mode = sys.argv[1:]
        if not label.isdecimal() or mode not in {"load", "quiet"}:
            raise ValueError("Expected run number and load or quiet")
        print(json.dumps(asyncio.run(run(label, mode == "load")), allow_nan=False))
