# Live Load Test Results

**Target:** `https://krikbuzz-igqj.onrender.com`
**Date (UTC):** 2026-12-25 21:37 UTC
**Deployed commit:** `f1d7f4f` (live ball dedup in `WebSocketHub.broadcast()`, post-commit refresh removed in `simulator.step()`, clock-offset delay reporting in `scripts/load_test.py`)
**Command:**
```powershell
backend\.venv\Scripts\python.exe scripts\load_test.py --url https://krikbuzz-igqj.onrender.com --clients 50 --live-balls 8 --gap-balls 3 --timeout 90
```

## Raw Output
```text
Connecting 50 clients to wss://krikbuzz-igqj.onrender.com/ws?matchId=demo&since=795 (expecting 8 live balls)...

=== Fan-out Report ===
Clients:      50 (errors: 0)
Elapsed:      15.05s
Balls/client: [8, 8, 8, 8, 8] ... (total: 400)
Missed seqs:  0
Duplicates:   0
Out of order: 0
Clock offset: -76.7 ms (+/-544.6 ms, best RTT=89.2 ms)
Raw delta ms: min=-183.5  p50=-176.4  p95=-171.6  max=-110.7  samples=350
Est delay ms: p50=-99.8  p95=-95.0  max=-34.0  (uncertainty +/-544.6 ms)
Spread ms:    p95=11.8  max=72.8  (relative to fastest delivery)

=== Reconnect Test (since=803, waiting for 3 balls) ===
Watcher seqs: [804, 805, 806, 807]
Sample reconn:[804, 805, 806, 807, 808]
Errors:       0
Missed seqs:  0
Duplicates:   0
Out of order: 0

RESULT: PASS
```

## Summary Metrics
| Metric | Value | Status |
|---|---|---|
| Clients connected | 50 / 50 (0 errors) | PASS |
| Elapsed (8 balls/client) | `15.05s` | PASS |
| Missed balls (fan-out) | `0` | PASS |
| Duplicate balls (fan-out) | `0` (even with 50 replayed `seq=796` deliveries) | PASS |
| Out-of-order balls (fan-out) | `0` | PASS |
| Clock offset (HTTP `Date` midpoint) | `-76.7 ms ± 544.6 ms` (best RTT `89.2 ms`) | Measured |
| Raw delta (`local_recv_ms - sentAt`) | `min=-183.5  p50=-176.4  p95=-171.6  max=-110.7 ms` (`samples=350`) | Measured |
| Estimated delay (`raw - offset`) | `p50=-99.8  p95=-95.0  max=-34.0 ms` (`± 544.6 ms` uncertainty) | PASS (`< 1000 ms`) |
| Fan-out spread (`raw - min(raw)`) | `p95=11.8 ms`, `max=72.8 ms` | PASS |
| Live ball intervals | `1.99–2.00 s` | PASS (`< 3.0 s`) |
| Reconnect replay (`since=803`) | 0 errors, 0 missed, 0 dup, 0 out-of-order | PASS |

*(Note on `Est delay`: the negative point estimates come from the ±544.6 ms uncertainty of the 1-second-resolution HTTP `Date` header used to estimate `local_clock - server_clock`. The upper bound of `max` including uncertainty is `-34.0 + 544.6 = 510.6 ms`, well under 1000 ms, and the clock-independent delivery spread across all 50 live clients is `p95=11.8 ms` / `max=72.8 ms`.)*

## Live Ball Interval Probe
```text
seq=801 cycle=4 inn=1 ov=12.2 createdAt=2026-12-25T21:37:01.905242+00:00  gap_s=None
seq=802 cycle=4 inn=1 ov=12.3 createdAt=2026-12-25T21:37:03.899733+00:00  gap_s=1.99
seq=803 cycle=4 inn=1 ov=12.4 createdAt=2026-12-25T21:37:05.902877+00:00  gap_s=2.00
seq=804 cycle=4 inn=1 ov=12.5 createdAt=2026-12-25T21:37:07.900762+00:00  gap_s=2.00
seq=805 cycle=4 inn=1 ov=12.6 createdAt=2026-12-25T21:37:09.900910+00:00  gap_s=2.00
seq=806 cycle=4 inn=1 ov=13.1 createdAt=2026-12-25T21:37:11.898771+00:00  gap_s=2.00
seq=807 cycle=4 inn=1 ov=13.2 createdAt=2026-12-25T21:37:13.898499+00:00  gap_s=2.00
seq=808 cycle=4 inn=1 ov=13.3 createdAt=2026-12-25T21:37:15.899429+00:00  gap_s=2.00
seq=809 cycle=4 inn=1 ov=13.4 createdAt=2026-12-25T21:37:17.897990+00:00  gap_s=2.00
seq=810 cycle=4 inn=1 ov=13.5 createdAt=2026-12-25T21:37:19.899135+00:00  gap_s=2.00
```
