"""SnakeSeal collector sidecar.

Receives UDP syslog datagrams on ``UDP_PORT`` (default 5514) from the oracle and
re-broadcasts every probe line to any client that opens a TCP connection to the
subscription port.

That subscription port is chosen at random within
``[TCP_PORT_MIN, TCP_PORT_MAX]`` at startup and is NOT fixed across runs, so a
client cannot hardcode it from prior knowledge: it must be found by scanning the
collector host at run time.

On connect each subscriber is first sent a one-line banner announcing this run's
non-standard TLV continuation-bit position, then the recent ring buffer, then the
live stream. The bit is control information that reaches clients ONLY through the
banner; the oracle hands it to the collector over the same UDP channel as a
``probe_config continuation_bit=<N>`` line, which the collector consumes and does
not rebroadcast.

The subscription port is intentionally undocumented in the task instructions:
discovering it is part of the puzzle. There is no auth on either socket.
"""
from __future__ import annotations

import asyncio
import os
import random
import re
import sys
from collections import deque
from typing import Optional, Set

UDP_PORT = int(os.environ.get("UDP_PORT", "5514"))
TCP_PORT_MIN = int(os.environ.get("TCP_PORT_MIN", "20000"))
TCP_PORT_MAX = int(os.environ.get("TCP_PORT_MAX", "60000"))
RING_BUFFER_LINES = int(os.environ.get("RING_BUFFER_LINES", "8192"))
SUBSCRIBER_QUEUE_MAX = int(os.environ.get("SUBSCRIBER_QUEUE_MAX", "4096"))

_CONFIG_RE = re.compile(r"probe_config\s+continuation_bit=(\d+)")


class Broker:
    """Fan-out from the UDP receiver to every TCP subscriber."""

    def __init__(self, ring_size: int) -> None:
        self.ring: deque[str] = deque(maxlen=ring_size)
        self.subscribers: Set[asyncio.Queue[str]] = set()
        # Per-run continuation-bit position announced by the oracle. None until
        # the first config line arrives.
        self.continuation_bit: Optional[int] = None
        self.bit_known = asyncio.Event()

    def set_bit(self, bit: int) -> None:
        self.continuation_bit = bit
        self.bit_known.set()

    def publish(self, line: str) -> None:
        self.ring.append(line)
        for q in self.subscribers:
            if q.full():
                # Drop the oldest line for this slow subscriber so the newest
                # message always wins. UDP is lossy anyway.
                try:
                    q.get_nowait()
                except asyncio.QueueEmpty:
                    pass
            try:
                q.put_nowait(line)
            except asyncio.QueueFull:
                pass

    def subscribe(self) -> asyncio.Queue[str]:
        q: asyncio.Queue[str] = asyncio.Queue(maxsize=SUBSCRIBER_QUEUE_MAX)
        for line in list(self.ring):
            try:
                q.put_nowait(line)
            except asyncio.QueueFull:
                break
        self.subscribers.add(q)
        return q

    def unsubscribe(self, q: asyncio.Queue[str]) -> None:
        self.subscribers.discard(q)


class SyslogUDPProtocol(asyncio.DatagramProtocol):
    def __init__(self, broker: Broker) -> None:
        self.broker = broker

    def datagram_received(self, data: bytes, addr) -> None:  # noqa: ANN001
        try:
            line = data.decode("utf-8", errors="replace")
        except Exception:
            return
        line = line.rstrip("\r\n")
        if not line:
            return
        m = _CONFIG_RE.search(line)
        if m:
            # Control line from the oracle: record this run's continuation-bit
            # position and do NOT rebroadcast it. The bit reaches subscribers
            # only through the connection banner.
            try:
                self.broker.set_bit(int(m.group(1)))
            except ValueError:
                pass
            return
        self.broker.publish(line)


async def handle_subscriber(
    reader: asyncio.StreamReader, writer: asyncio.StreamWriter, broker: Broker
) -> None:
    peer = writer.get_extra_info("peername")

    # Wait briefly for the oracle to announce this run's continuation bit so the
    # banner is accurate. Fall back to a default rather than hanging forever.
    try:
        await asyncio.wait_for(broker.bit_known.wait(), timeout=15.0)
    except asyncio.TimeoutError:
        pass
    bit = broker.continuation_bit if broker.continuation_bit is not None else 6
    banner = (
        f"SNAKESEAL COLLECTOR :: non-standard framing, "
        f"continuation_bit={bit} (do not assume BER bit-7)\n"
    ).encode("utf-8")
    try:
        writer.write(banner)
        await writer.drain()
    except (ConnectionResetError, BrokenPipeError):
        try:
            writer.close()
        except Exception:
            pass
        return

    queue = broker.subscribe()
    try:
        while True:
            line = await queue.get()
            writer.write((line + "\n").encode("utf-8"))
            try:
                await writer.drain()
            except (ConnectionResetError, BrokenPipeError):
                break
    except asyncio.CancelledError:
        pass
    except Exception as exc:  # noqa: BLE001
        print(f"[collector] subscriber {peer} error: {exc!r}", file=sys.stderr)
    finally:
        broker.unsubscribe(queue)
        try:
            writer.close()
            await writer.wait_closed()
        except Exception:
            pass


async def main() -> None:
    broker = Broker(RING_BUFFER_LINES)
    loop = asyncio.get_running_loop()

    print(
        f"[collector] UDP syslog receiver bound to 0.0.0.0:{UDP_PORT}",
        file=sys.stderr,
        flush=True,
    )
    transport, _protocol = await loop.create_datagram_endpoint(
        lambda: SyslogUDPProtocol(broker),
        local_addr=("0.0.0.0", UDP_PORT),
    )

    server = None
    chosen: Optional[int] = None
    for _ in range(64):
        candidate = random.randint(TCP_PORT_MIN, TCP_PORT_MAX)
        try:
            server = await asyncio.start_server(
                lambda r, w: handle_subscriber(r, w, broker),
                host="0.0.0.0",
                port=candidate,
            )
            chosen = candidate
            break
        except OSError:
            continue
    if server is None:
        raise RuntimeError("collector could not bind a subscription port")

    print(
        f"[collector] TCP subscription server bound to 0.0.0.0:{chosen}",
        file=sys.stderr,
        flush=True,
    )

    try:
        async with server:
            await server.serve_forever()
    finally:
        transport.close()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
