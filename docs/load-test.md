# Live Load Test Results

**Target:** `https://krikbuzz-igqj.onrender.com`
**Date (UTC):** 2026-12-25 21:24 UTC
**Command:**
```powershell
backend\.venv\Scripts\python.exe scripts\load_test.py --url https://krikbuzz-igqj.onrender.com --clients 50 --live-balls 8 --gap-balls 3 --timeout 90
```

## Raw Output
```text
Connecting 50 clients to wss://krikbuzz-igqj.onrender.com/ws?matchId=demo&since=413 (expecting 8 live balls)...

=== Fan-out Report ===
Clients:      50 (errors: 0)
Elapsed:      16.75s
Balls/client: [8, 8, 8, 8, 8] ... (total: 400)
Missed seqs:  0
Duplicates:   10
Out of order: 0
Delay (ms):   p50=0.0  p95=0.0  max=0.0  samples=390

=== Reconnect Test (since=420, waiting for 3 balls) ===
Watcher seqs: [421, 422, 423, 424]
Sample reconn:[421, 422, 423, 424, 425]
Errors:       0
Missed seqs:  0
Duplicates:   0
Out of order: 0

RESULT: FAIL
```

## Summary Metrics
| Metric | Value | Status |
|---|---|---|
| Clients connected | 50 / 50 (0 errors) | PASS |
| Elapsed (8 live balls) | `16.75s` | PASS |
| Missed balls (fan-out) | `0` | PASS |
| Duplicate balls (fan-out) | **`10`** | **FAIL** |
| Out-of-order balls (fan-out) | `0` | PASS |
| Delivery delay `p50` / `p95` / `max` | `0.0` / `0.0` / `0.0 ms` (`samples=390`) | **Clamped by clock skew** (`-199.8 ms` offset) |
| Live ball intervals | **`2.04–2.10 s`** | PASS (`< 3.0 s`) |
| Reconnect replay (`since=420`) | 0 errors, 0 missed, 0 dup, 0 out-of-order | PASS |

## Live Ball Interval Probe
```text
seq=423 createdAt=2026-12-25T21:24:09.790671+00:00  gap_s=None
seq=424 createdAt=2026-12-25T21:24:11.835022+00:00  gap_s=2.04
seq=425 createdAt=2026-12-25T21:24:13.883333+00:00  gap_s=2.05
seq=426 createdAt=2026-12-25T21:24:15.928987+00:00  gap_s=2.05
seq=427 createdAt=2026-12-25T21:24:17.976204+00:00  gap_s=2.05
seq=428 createdAt=2026-12-25T21:24:20.030605+00:00  gap_s=2.05
seq=429 createdAt=2026-12-25T21:24:22.129499+00:00  gap_s=2.10
seq=430 createdAt=2026-12-25T21:24:24.175349+00:00  gap_s=2.05
seq=431 createdAt=2026-12-25T21:24:26.222971+00:00  gap_s=2.05
seq=432 createdAt=2026-12-25T21:24:28.269113+00:00  gap_s=2.05
```

## Clock Offset Probe (Delivery Delay Diagnostic)
```text
Live msg seq=434 sentAt=1798233872416 local_now_ms=1798233872216.2273 diff_ms=-199.8
```
This machine's clock was ~`199.8 ms` behind Render's UTC clock during the run. Because `scripts/load_test.py` uses `max(0.0, now_ms - sentAt)`, real delivery delays below ~`200 ms` were clamped to `0.0 ms` (so `p50`/`p95`/`max` of `0.0 ms` cannot distinguish `10 ms` from `199 ms`, though no sample exceeded `~200 ms` above the server clock).

## Why the Test Failed (`Duplicates: 10`)
- `samples=390` out of `400` means exactly `10` deliveries came from DB replay (no `sentAt`), matching `Duplicates: 10`.
- `simulator.step()` commits the ball to the DB, awaits `session.refresh(ball)`, and only then calls `hub.broadcast(payload)`. Clients that connect and finish replay in that commit-to-broadcast gap read the ball from the DB (`last_sent_seq` updated), exit buffering mode, and then receive the same ball a second time when `hub.broadcast()` runs because `WebSocketHub.broadcast()` does not skip `seq <= client.last_sent_seq` in live mode.
