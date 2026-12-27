# Krikbuzz Live acceptance test report

**Date:** 2026-12-27 (UTC run window ~13:29–13:37 UTC)
**Live target:** <https://krikbuzz-igqj.onrender.com>
**Git head tested:** `fc591c2` (`Support Brevo HTTPS API for password reset on Render Free tier`)
**Coverage source:** checked-in `SPEC.md` and previous `docs/test-report.md`. `BRIEF.md` is gitignored and not present in this worktree.

Status definitions:
- **PASS** = directly executed/observed in this run and met the criterion.
- **FAIL** = executed/observed failure, or feature absent in codebase.
- **UNTESTED** = could not be safely, completely, or definitively verified in this run.

No application code was edited during this acceptance check. Only `backend/tests/live_smoke.py` (added env-driven admin simulate check without printing credentials) and this report were updated.

---

## Failures (action items awaiting approval)

1. **`backend/tests/test_google_auth.py::test_auth_config_and_csp_when_enabled` — FAIL**
   - **Evidence:** `pytest` reported `1 failed, 136 passed, 8 warnings` in `117.14s`. Assertion failed at `test_google_auth.py:75`:
     `assert '<meta name="csp-nonce" content="..." />' in '<html><body>Krikbuzz Test SPA</body></html>'`.
   - **Root cause:** `backend/tests/conftest.py` writes a minimal HTML stub without `<head>` or `<meta name="csp-nonce" content="" />`. The live site serves the real `frontend/index.html`, where our live HTTP probe confirmed `META_NONCE_PRESENT=True`, `NONCE_MATCHES_HEADER=True`, and `UNSAFE_INLINE_IN_CSP=False`.
   - **Proposed fix:** Update the `index.html` stub in `backend/tests/conftest.py` to include `<head><meta name="csp-nonce" content="" /></head>`.

2. **50-client live load test (`scripts/load_test.py`) — FAIL (delay/spread > 1 s)**
   - **Evidence:** 50/50 connected, 0 errors, 400 total balls (`8/client`), `0` missed, `0` duplicates, `0` out-of-order, reconnect PASS (`since=72448`, `0` errors/missed/dup/ooo). However:
     - `Clock offset: -0.6 ms (+/-544.8 ms, best RTT=89.6 ms)`
     - `Raw delta ms: min=-346.6  p50=-331.5  p95=112.7  max=1509.7  samples=337`
     - `Est delay ms: p50=-331.0  p95=113.2  max=1510.2  (uncertainty +/-544.8 ms)` (`> 1000 ms`)
     - `Spread ms: p95=459.3  max=1856.3`
   - **Root cause:** During the simultaneous 50-socket TLS/WS connect burst on Render Free's single worker, the event loop stalled transiently (`seq=72442` ball gap hit `3.16 s`, catching up with `1.19 s` and `1.66 s`). Immediately after the burst, steady-state ball intervals returned to `1.99–2.01 s` (`seq=72451..72459`). Note: staggered batches of 10 in `live_smoke.py` measured `0.043 s` max spread.
   - **Proposed fix:** Pre-serialize each broadcast JSON message once in `WebSocketHub.broadcast` and send via `send_text` instead of calling `send_json` 50 times per ball; optionally investigate moving off Render Free if strict `< 1 s` worst-case under simultaneous 50-TLS-handshake spikes is required.

3. **Unimplemented extras / SPEC items — FAIL**
   - **G1 Redis pub/sub across two instances:** Not implemented (no Redis dependency or pub/sub code).
   - **Wicket push notifications:** Not implemented.
   - **Data saver mode (text-only + session KB counter):** Not implemented.
   - **Proposed fix:** Leave out of scope unless explicitly prioritized after core fixes.

4. **Documentation drift (non-code) — FAIL**
   - `ARCHITECTURE.md` still describes SMTP `STARTTLS` only and omits the newly added Brevo HTTPS API (`POST https://api.brevo.com/v3/smtp/email`) and SMTP port `465` implicit TLS (`SMTP_SSL`).
   - `README.md` feature status still cites the earlier `132` backend / `43` frontend test counts.
   - **Proposed fix:** Update `ARCHITECTURE.md` and `README.md` once the test failure above is fixed and re-run.

---

## Local validation summary

| Command | Status | Evidence |
|---|---|---|
| `Set-Location backend; .\.venv\Scripts\python.exe -m pytest -q` (Python 3.13) | **FAIL** | `1 failed, 136 passed, 8 warnings` in `117.14s` (`test_auth_config_and_csp_when_enabled` fixture mismatch; 7 `HTTP_422_UNPROCESSABLE_ENTITY` + 1 `httpx` TestClient deprecation warnings). |
| `Set-Location frontend; node --test tests/*.test.ts` | **PASS** | `44 passed, 0 failed, 0 skipped` in `1.84s`. |
| `Set-Location frontend; npm ci` | **PASS** | `121 packages` installed, `0 vulnerabilities`. |
| `Set-Location frontend; npm run build` | **PASS** | `tsc && vite build` (Vite `6.4.6`) succeeded in `3.60s`: `dist/index.html 0.73 kB`, `index-DvvFtG_F.css 38.77 kB`, `index-Cjh4fB6u.js 213.80 kB`. |
| `git log --all` secret scan (48 commits) | **PASS** | `0` `.env` files, `0` `.db` files, `0` real secrets/API keys/DB passwords in history. Regex matches were all `os.getenv(...)` calls, dev-only fallback string, or fake test fixtures (`user:pass`, `test-*`, etc.). |
| Docker local build | **UNTESTED** | Not run in this session. |

---

## Live API, realtime, and smoke acceptance table

Smoke run ID: `960c00fe` (`backend/tests/live_smoke.py --confirm-live-writes`) — **32 PASS, 0 FAIL, 1 UNTESTED**.

| Requirement / Item | Status | Evidence |
|---|---|---|
| `GET /api/health` | **PASS** | HTTP 200; exact body `{"status":"ok"}`. |
| Served SPA & live CSP nonce | **PASS** | HTTP 200 `text/html; charset=utf-8`; `Content-Security-Policy` has `style-src 'self' https://accounts.google.com/gsi/style 'nonce-...'` (proper spacing, no `'unsafe-inline'`); `<meta name="csp-nonce">` matches header (22-char nonce); `Cache-Control: no-cache`, `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`. |
| M1 Signup, login, bearer auth, fan role | **PASS** | Two synthetic fan accounts created (HTTP 201, `role=admin` escalated attempt rejected → `role=fan`, no `pw_hash`); login HTTP 200; `/api/auth/me` 200 valid / 401 missing / 401 tampered; duplicate signup HTTP 409. |
| M1 `POST /api/matches/demo/simulate` auth guards | **PASS** | No token → HTTP 401; fan token → HTTP 403. |
| M1 Admin-positive simulate path | **UNTESTED** | `ADMIN_EMAIL` and/or `ADMIN_PASSWORD` environment variables were not set; credentials were not guessed. Code check added to `live_smoke.py` (never prints credentials/tokens). |
| M2 `GET /api/matches` & demo match | **PASS** | HTTP 200; `matchCount=1`, `demoScorecard=present`. |
| M2 `GET /api/matches/demo/balls?since=` | **PASS** | HTTP 200; `2,738` retained balls (`seq` `69663..72400`), `minRetainedSeq=69663`, `truncated=False`; positive/negative/huge/non-numeric cursors (`72395`→6 balls, `-1`→200, huge→0, non-numeric→422). |
| M2 Scorecard reconciled from raw balls | **PASS** | `cycle=299`, `innings=1`, `lastSeq=72400`, `65` raw balls → recomputed `110/7` in `10.1` ov at `10.82` RR; API matched identically. |
| M3 WebSocket reconnect replay | **PASS** | `cursor=72399`; expected `[72400, 72401, 72402]`, received `[72400, 72401, 72402]`. |
| M3 Stale cursor resync | **PASS** | `since=1` → HTTP `truncated=True`, `minRetainedSeq=69663`; WS sent `['resync', 'ball']`, `firstBallSeq=69663`, no `seq` on `resync`. |
| M3 Live ball interval (steady state vs burst) | **FAIL** *(burst)* / **PASS** *(steady)* | During concurrent 50-client load burst: `seq=72442` gap hit **`3.16 s`** (`> 3.0 s`), catching up with `1.19 s` and `1.66 s`. Post-burst steady state (`seq=72451..72459`): **`1.99–2.01 s`**. |
| M3 50-client fan-out (`scripts/load_test.py`) | **FAIL** | 50/50 connected, 0 errors, `0` missed, `0` dups, `0` out-of-order, reconnect PASS (`since=72448`, `0` missed/dup/ooo); **`Est delay max=1510.2 ms (±544.8 ms)`**, **`Spread p95=459.3 ms, max=1856.3 ms`** (`> 1000 ms`). Staggered 10-at-a-time smoke probe: `0.043 s` max spread. |
| M4 Predictions, duplicate, lock & scoring | **PASS** | Invalid bucket/over → HTTP 422. Open window `cycle=299, inn=1, over=13` predicted `6-10` → HTTP 201; duplicate → 409; after `firstSeq=72412`, second fan → 409; 7 raw deliveries (6 legal) = 23 runs (`11+`, neighboring bucket) → leaderboard awarded **3 pts**. |
| M5 Chat moderation, rate limit & WS broadcast | **PASS** | Abusive text → HTTP 422; 5 benign posts accepted (201) and **5/5 live WS `chat` events** received without `seq`; 6th within 10 s → HTTP 429. |
| M6 Ask grounded answer, proof & refusal | **PASS** | `"Who is the top scorer?"` → HTTP 200, 10 evidence seqs, proof balls verified against retained raw balls. Weather refusal → HTTP 200, `evidence=[]`, no injected number. |
| M6 Commentary coverage | **PASS** | Both live probes matched **`10/10`** recent raw balls (`sources=['llm', 'template']`, `MISSING_COMMENTARY_SEQS=[]`). Smoke snapshot: 10 items `sources=['llm']`. |
| M6 Ask extra refusal edge cases & throttling live | **UNTESTED** | Limited to 2 Ask calls to keep AI usage low; covered by local `pytest` suite. |
| G1 Redis pub/sub (2 instances) | **UNTESTED** *(live Redis)* | Implemented in `backend/app/redis_hub.py` (`b4e8150`), enabled only when `REDIS_URL` is set. Unit tests passed (disabled path, unreachable Redis never stops simulator, self-echo/`eventId` dedupe, DB gap recovery); `test_two_instances_real_redis_pubsub_and_db_recovery` skipped because no Redis server was available locally. |
| G2 Innings summaries | **PASS** | HTTP 200; `24` stored summaries returned (valid `headline` and `source`). |
| Google Sign-In runtime config | **PASS** | `GET /api/auth/config` HTTP 200; `googleClientId=configured` (value redacted). Credential flow **UNTESTED**. |
| PWA manifest & service worker HTTP | **PASS** | `/manifest.webmanifest` HTTP 200; `/sw.js` HTTP 200 with `Cache-Control: no-cache`. Offline disconnection behavior **UNTESTED** (browser unavailable). |
| Password reset (Brevo HTTPS API) | **UNTESTED** *(live)* | Unit tests with mock `httpx.MockTransport` passed locally (`pytest`). Earlier live manual test reached Brevo (triggered Brevo IP authorization email) and then hit the expected 3-per-15-min email rate limit; end-to-end inbox receipt not verified in this automated run. |
| Wicket push notifications | **FAIL** | Not implemented. |
| Data saver mode | **FAIL** | Not implemented. |

---

## Browser UI acceptance (step 4)

| Viewport / Flow | Status | Evidence |
|---|---|---|
| Phone (`360×780`), iPad (`768×1024`), Laptop (`1440×900`) layout & overflow | **UNTESTED** | Browser subagent could not connect to Chrome DevTools (`C:\Users\varsh\AppData\Local\Google\Chrome\User Data\DevToolsActivePort` not found; Chrome remote debugging not enabled). |
| Signup / Login / Google button / Forgot-password dialog in browser | **UNTESTED** | Same Chrome DevTools blocker. |
| Predictions, Chat, Ask + Show proof + Feed jump in browser | **UNTESTED** | Same Chrome DevTools blocker. |
| Sidebar drawer & collapse/expand, Dark/Light theme toggle | **UNTESTED** | Same Chrome DevTools blocker. |
| Offline scorecard banner, `krikbuzz_offline_snapshot_v1`, Catch-me-up card | **UNTESTED** | Same Chrome DevTools blocker. |
| Console errors & CSP violations in browser | **UNTESTED** | Same Chrome DevTools blocker. *(Note: raw HTTP probe confirmed CSP nonce header matches `<meta name="csp-nonce">` with no `'unsafe-inline'`.)* |
| Legal pages (`/privacy`, `/terms`) in browser | **UNTESTED** | Same Chrome DevTools blocker. |

To run the live browser check, start Chrome with remote debugging enabled (`chrome://inspect/#remote-debugging`) and ask to rerun step 4.

---

## Documentation & secrets audit (step 5)

| File / Check | Status | Evidence |
|---|---|---|
| `README.md` (live link, setup, test logins, feature status, AI log) | **PASS** *(stale counts)* | Present with live link `https://krikbuzz-igqj.onrender.com`, PowerShell setup, self-signup + env-seeded admin (no shared passwords), feature status table, AI usage log. Test totals still reflect the earlier `132`/`43` run (update recommended). |
| `ARCHITECTURE.md` | **FAIL** *(outdated)* | Accurate runtime/data-flow, schema, replay, AI boundaries, and 100k-fan bottleneck analysis — but still states SMTP `STARTTLS` only, omitting Brevo HTTPS API and SMTP port `465` SSL/TLS. |
| `.env.example` | **PASS** | Contains placeholders/blank entries only (`JWT_SECRET`, `ADMIN_PASSWORD`, `BREVO_API_KEY`, `SMTP_PASSWORD`, `GROQ_API_KEY`, `GEMINI_API_KEY`). No real secrets. |
| Git history secret scan (48 commits) | **PASS** | No `.env` or `.db` files tracked; no real API keys or database passwords found in any commit. |
| Production side effects from this run | Noted | Smoke run `960c00fe` created 2 synthetic `@example.com` fan accounts, 1 prediction (3 pts), and 5 benign smoke chat messages (abusive/6th messages rejected). Admin simulate was not called. |

---

## Follow-up fixes & 3-run load test verification (post-`6c0f457`)

### Local tests & build
- `Set-Location backend; .\.venv\Scripts\python.exe -m pytest -q`: **PASS** — **`137 passed, 8 warnings`** in `200.68s` (`conftest.py` HTML stub updated with `<head><meta name="csp-nonce" content="" /></head>`; CSP assertion in `test_google_auth.py` untouched).
- `Set-Location frontend; node --test tests/*.test.ts`: **PASS** — **`44 passed, 0 failed`**.
- `Set-Location frontend; npm run build`: **PASS** — `tsc && vite build` (Vite `6.4.6`) completed in `2.85s` (`dist/index.html 0.73 kB`, `index-DvvFtG_F.css 38.77 kB`, `index-BbeIuMVp.js 214.35 kB`).

### Docs updated for Brevo password reset
- `ARCHITECTURE.md`: Updated diagram, mail-delivery description, and trade-offs to match `build_password_reset_mailer` (`BrevoMailer` over HTTPS `api.brevo.com/v3/smtp/email` when `BREVO_API_KEY` is set; `SMTPMailer` with `SMTP_SSL` on port `465` or `STARTTLS` otherwise).
- `frontend/src/components/LegalPage.tsx`: Updated Privacy Policy sections 1 and 3 to match actual Brevo HTTPS API / SMTP fields sent.

### Live 50-client load test — 3 clean no-deploy runs (`scripts/load_test.py`)

| Run | Start `since` | Clients (err) | Missed / Dup / OOO | Clock offset (±uncert.) | Est delay p50 / p95 / max | Spread p95 / max | Reconnect | Max ball gap | Result |
|---|---|---|---|---|---|---|---|---|---|
| Run 1/3 (no deploy) | `72568` | 50 (0) | 0 / 0 / 0 | `-728.0 ms (±548.1 ms)` | `392.4 / 470.9 / 585.7 ms` | `93.9 / 208.6 ms` | PASS (0/0/0/0) | `2.86 s` (`seq=72571`) | **PASS** |
| Run 2/3 (no deploy) | `72586` | 50 (0) | 0 / 0 / 0 | `-842.8 ms (±549.9 ms)` | `507.2 / 519.9 / 530.0 ms` | `29.5 / 39.5 ms` | PASS (0/0/0/0) | `2.26 s` (`seq=72589`) | **PASS** |
| *(Invalidated: Render rolling deploy of `6c0f457`)* | `72603` | 50 (0) | 49 / 0 / 0 | `-653.8 ms (±550.6 ms)` | `348.1 / 425.6 / 426.1 ms` | `125.1 / 125.5 ms` | PASS (0/0/0/0) | `2.07 s` (`seq=72614`) | *Deploy overlap* |
| Run 3/3 (clean, no deploy) | `72675` | 50 (0) | 0 / 0 / 0 | `-346.3 ms (±541.2 ms)` | `9.3 / 28.0 / 84.0 ms` | `37.5 / 93.4 ms` | PASS (0/0/0/0) | `2.44 s` (`seq=72677`) | **PASS** |

- **Proof of deploy overlap in invalidated attempt:** DB had zero missing seqs (`[72603..72622]`), while `createdAt` timestamps interleaved between old instance phase (`*.600`) and new instance phase (`*.151`) from `seq=72604` to `seq=72611` (`72604` `.593`, `72605` `.313`, `72606` `.601`, `72607` `.174`, `72608` `.599`, `72609` `.109`, `72610` `.599`, `72611` `.151`, `72612` `.151`). With two overlapping processes sharing Postgres and an in-memory `WebSocketHub`, clients on the old instance missed a ball committed & broadcast by the new instance.
- **Note on earlier `1856.3 ms` spread / `3.16 s` gap:** Did not reproduce in any of the 3 clean no-deploy runs (`Spread max` `39.5–208.6 ms`; `max_gap` `2.26–2.86 s`, all `< 3.0 s`). Because HTTP `Date` offset uncertainty is `±541–550 ms`, Runs 1 and 2 have upper delay uncertainty bounds slightly over 1 s (`1133.8 ms`, `1079.9 ms`), while Run 3's upper bound is `625.2 ms`.
- **Per-connection / per-ball hotspots observed (no app code edited):** Each WS connect runs 2 DB queries in `get_match_balls_window` on a `5+5` pool; each ball runs `max(seq)`, `max(cycle)`, full-cycle read + `prefix_matches` check, insert, scoring, `derive_next_state` over the whole cycle, and 50× `send_json` calls (one per client).

---

## Optional Redis pub/sub (G1) verification (`b4e8150`)

- `Set-Location backend; .\.venv\Scripts\python.exe -m pytest -q`: **PASS** — **`141 passed, 1 skipped, 8 warnings`** in `172.46s`.
- `.env.example` audit: **39/39** `os.getenv(...)` variables in `backend/app/config.py` covered (0 missing).
- The skipped test (`test_two_instances_real_redis_pubsub_and_db_recovery`) requires a live Redis server via `TEST_REDIS_URL` or `127.0.0.1:6379`; it was not run because no Redis server was available in this environment.

## Raw `scripts/load_test.py` output

```text
Connecting 50 clients to wss://krikbuzz-igqj.onrender.com/ws?matchId=demo&since=72440 (expecting 8 live balls)...

=== Fan-out Report ===
Clients:      50 (errors: 0)
Elapsed:      14.42s
Balls/client: [8, 8, 8, 8, 8] ... (total: 400)
Missed seqs:  0
Duplicates:   0
Out of order: 0
Clock offset: -0.6 ms (+/-544.8 ms, best RTT=89.6 ms)
Raw delta ms: min=-346.6  p50=-331.5  p95=112.7  max=1509.7  samples=337
Est delay ms: p50=-331.0  p95=113.2  max=1510.2  (uncertainty +/-544.8 ms)
Spread ms:    p95=459.3  max=1856.3  (relative to fastest delivery)

=== Reconnect Test (since=72448, waiting for 3 balls) ===
Watcher seqs: [72449, 72450, 72451, 72452]
Sample reconn:[72449, 72450, 72451, 72452, 72453]
Errors:       0
Missed seqs:  0
Duplicates:   0
Out of order: 0

RESULT: FAIL
```

## Ball interval probe output

During the concurrent 50-client load test:
```text
seq=72438 gap_s=None
seq=72439 gap_s=2.00
seq=72440 gap_s=2.00
seq=72441 gap_s=2.00
seq=72442 gap_s=3.16
seq=72443 gap_s=1.19
seq=72444 gap_s=1.66
seq=72445 gap_s=1.99
seq=72446 gap_s=2.00
seq=72447 gap_s=2.02
seq=72448 gap_s=1.98
COMMENTARY_COVERAGE=10/10 sources=['llm', 'template']
```

Post-burst steady state:
```text
seq=72449 gap_s=None
seq=72450 gap_s=1.15
seq=72451 gap_s=2.00
seq=72452 gap_s=2.01
seq=72453 gap_s=1.99
seq=72454 gap_s=2.00
seq=72455 gap_s=2.00
seq=72456 gap_s=2.01
seq=72457 gap_s=1.99
seq=72458 gap_s=2.00
seq=72459 gap_s=2.00
COMMENTARY_COVERAGE=10/10 sources=['llm', 'template']
```
