"""Load test for Krikbuzz Live WebSocket fan-out and reconnect replay (PLAYBOOK.md).

Usage:
    python scripts/load_test.py --url http://127.0.0.1:8000 --clients 50 --live-balls 10
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from dataclasses import dataclass, field
from urllib.parse import urlsplit, urlunsplit

import httpx
import websockets


@dataclass
class ClientResult:
    client_id: int
    seqs: list[int] = field(default_factory=list)
    delays_ms: list[float] = field(default_factory=list)
    error: str | None = None


def to_ws_base(raw_url: str) -> str:
    url = raw_url.strip().rstrip("/")
    parts = urlsplit(url)
    if parts.scheme == "http":
        return urlunsplit(("ws", parts.netloc, parts.path, "", ""))
    if parts.scheme == "https":
        return urlunsplit(("wss", parts.netloc, parts.path, "", ""))
    if parts.scheme in {"ws", "wss"}:
        return url
    raise ValueError(f"Unsupported URL scheme in {raw_url!r}")


def to_http_base(raw_url: str) -> str | None:
    url = raw_url.strip().rstrip("/")
    parts = urlsplit(url)
    if parts.scheme in {"http", "https"}:
        return url
    if parts.scheme == "ws":
        return urlunsplit(("http", parts.netloc, parts.path, "", ""))
    if parts.scheme == "wss":
        return urlunsplit(("https", parts.netloc, parts.path, "", ""))
    return None


def percentile(values: list[float], p: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = min(len(ordered) - 1, max(0, int(round((p / 100.0) * (len(ordered) - 1)))))
    return ordered[idx]


def analyze_seqs(seqs: list[int]) -> tuple[int, int, int]:
    """Return (missed, duplicate, out_of_order) counts for a single client sequence list."""
    if not seqs:
        return 0, 0, 0
    seen: set[int] = set()
    duplicates = 0
    out_of_order = 0
    prev = seqs[0]
    seen.add(prev)

    for seq in seqs[1:]:
        if seq in seen:
            duplicates += 1
        seen.add(seq)
        if seq < prev:
            out_of_order += 1
        prev = seq

    expected_count = max(seen) - min(seen) + 1
    missed = max(0, expected_count - len(seen))
    return missed, duplicates, out_of_order


async def fetch_current_last_seq(http_base: str | None, match_id: str) -> int:
    if not http_base:
        return 0
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            res = await client.get(f"{http_base}/api/matches")
            res.raise_for_status()
            for match in res.json().get("matches", []):
                if match.get("id") == match_id:
                    return int(match.get("lastSeq", 0))
    except Exception:
        pass
    return 0


async def run_client(
    client_id: int,
    ws_url: str,
    target_balls: int,
    timeout: float,
    ready_event: asyncio.Event | None = None,
) -> ClientResult:
    result = ClientResult(client_id=client_id)
    try:
        async with websockets.connect(ws_url, open_timeout=15.0, ping_interval=None) as ws:
            if ready_event is not None:
                ready_event.set()
            deadline = time.monotonic() + timeout
            while len(result.seqs) < target_balls:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    result.error = f"Timed out after receiving {len(result.seqs)}/{target_balls} balls"
                    break
                raw = await asyncio.wait_for(ws.recv(), timeout=remaining)
                now_ms = time.time() * 1000.0
                msg = json.loads(raw)
                if msg.get("type") != "ball":
                    continue
                result.seqs.append(int(msg["seq"]))
                if "sentAt" in msg and isinstance(msg["sentAt"], (int, float)):
                    result.delays_ms.append(max(0.0, now_ms - float(msg["sentAt"])))
    except Exception as exc:
        result.error = str(exc)
    return result


async def main() -> int:
    parser = argparse.ArgumentParser(description="Krikbuzz Live 50-client WebSocket load test")
    parser.add_argument("--url", required=True, help="Server base URL (http(s):// or ws(s)://)")
    parser.add_argument("--match-id", default="demo", help="Match ID (default: demo)")
    parser.add_argument("--clients", type=int, default=50, help="Concurrent WS clients (default: 50)")
    parser.add_argument("--live-balls", type=int, default=8, help="Live balls to collect per client")
    parser.add_argument("--gap-balls", type=int, default=3, help="Balls missed before reconnect test")
    parser.add_argument("--timeout", type=float, default=60.0, help="Per-phase timeout in seconds")
    args = parser.parse_args()

    ws_base = to_ws_base(args.url)
    http_base = to_http_base(args.url)
    baseline_seq = await fetch_current_last_seq(http_base, args.match_id)

    ws_url = f"{ws_base}/ws?matchId={args.match_id}&since={baseline_seq}"
    print(f"Connecting {args.clients} clients to {ws_url} (expecting {args.live_balls} live balls)...")

    t0 = time.monotonic()
    results = await asyncio.gather(
        *[
            run_client(i, ws_url, args.live_balls, args.timeout)
            for i in range(args.clients)
        ]
    )
    elapsed = time.monotonic() - t0

    total_missed = 0
    total_dups = 0
    total_ooo = 0
    errors = 0
    all_delays: list[float] = []
    min_last_seq = None

    for res in results:
        if res.error:
            errors += 1
        missed, dups, ooo = analyze_seqs(res.seqs)
        total_missed += missed
        total_dups += dups
        total_ooo += ooo
        all_delays.extend(res.delays_ms)
        if res.seqs:
            last = max(res.seqs)
            min_last_seq = last if min_last_seq is None else min(min_last_seq, last)

    p50 = percentile(all_delays, 50)
    p95 = percentile(all_delays, 95)
    pmax = max(all_delays) if all_delays else 0.0

    print("\n=== Fan-out Report ===")
    print(f"Clients:      {args.clients} (errors: {errors})")
    print(f"Elapsed:      {elapsed:.2f}s")
    print(f"Balls/client: {[len(r.seqs) for r in results][:5]} ... (total: {sum(len(r.seqs) for r in results)})")
    print(f"Missed seqs:  {total_missed}")
    print(f"Duplicates:   {total_dups}")
    print(f"Out of order: {total_ooo}")
    print(f"Delay (ms):   p50={p50:.1f}  p95={p95:.1f}  max={pmax:.1f}  samples={len(all_delays)}")

    # Reconnect test: let `gap_balls` pass while 5 clients are disconnected, then reconnect with since.
    reconnect_since = min_last_seq if min_last_seq is not None else baseline_seq
    print(f"\n=== Reconnect Test (since={reconnect_since}, waiting for {args.gap_balls} balls) ===")
    watcher_url = f"{ws_base}/ws?matchId={args.match_id}&since={reconnect_since}"
    watcher = await run_client(999, watcher_url, args.gap_balls + 1, args.timeout)
    reconn_results = await asyncio.gather(
        *[
            run_client(i, watcher_url, args.gap_balls + 2, args.timeout)
            for i in range(5)
        ]
    )

    reconn_missed = reconn_dups = reconn_ooo = reconn_errors = 0
    for res in reconn_results:
        if res.error:
            reconn_errors += 1
        m, d, o = analyze_seqs(res.seqs)
        reconn_missed += m
        reconn_dups += d
        reconn_ooo += o
        if res.seqs and res.seqs[0] != reconnect_since + 1:
            reconn_missed += max(0, res.seqs[0] - (reconnect_since + 1))

    print(f"Watcher seqs: {watcher.seqs}")
    print(f"Sample reconn:{reconn_results[0].seqs if reconn_results else []}")
    print(f"Errors:       {reconn_errors}")
    print(f"Missed seqs:  {reconn_missed}")
    print(f"Duplicates:   {reconn_dups}")
    print(f"Out of order: {reconn_ooo}")

    failed = (
        errors > 0
        or total_missed > 0
        or total_dups > 0
        or total_ooo > 0
        or pmax > 1000.0
        or reconn_errors > 0
        or reconn_missed > 0
        or reconn_dups > 0
        or reconn_ooo > 0
    )
    print(f"\nRESULT: {'FAIL' if failed else 'PASS'}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
