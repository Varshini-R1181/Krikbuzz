# Krikbuzz Live acceptance test report

**Date:** 2026-12-27
**Live target:** <https://krikbuzz-igqj.onrender.com>
**Coverage source:** the complete BRIEF.md supplied in the task context, plus the checked-in SPEC.md. The worktree itself does not contain BRIEF.md.

Status means **PASS** = directly observed or command passed, **FAIL** = absent or contrary evidence, and **UNTESTED** = not safely or definitively verified. A partial observation is called out rather than promoted to a full pass.

## Summary

- Local backend suite: **123 passed**, 10 warnings.
- Frontend Node tests: **41 passed**; production frontend build passed.
- Full live smoke run `a3e8f2a3`: **30 passed, 0 failed, 1 untested** (admin-positive simulate path).
- Separate live chat-broadcast run `9c6bb14a`: **2 passed, 0 failed, 0 untested**.
- A separate read-only stale-cursor probe passed. The full run and the supplementary probes are reported separately because the latter were added after the full run; the full production-write suite was not repeated.
- These are smoke-script check totals, not the M3 acceptance-criterion totals: the exact “every ball to every client within 1 s” criterion remains **UNTESTED**; only observed inter-client spread was measured.

## Local validation

| Command | Result |
|---|---|
| `Set-Location backend; python -m pytest -q` | **PASS** — 123 passed in 182.37 s; 10 warnings, including asyncio/deprecation and aiosqlite worker-thread warnings. |
| `Set-Location frontend; node --test tests/*.test.ts` | **PASS** — 41 passed, 0 failed, 0 skipped. |
| `Set-Location frontend; npm ci` | **PASS** — installed the locked frontend dependencies; audit reported 0 vulnerabilities. Required after the initial build found `tsc` missing. |
| `Set-Location frontend; npm run build` | **PASS** — TypeScript check and Vite production bundle completed; Vite 6.4.6 emitted `dist/index.html`, CSS, and JS. |
| `python -m py_compile backend/tests/live_smoke.py` | **PASS** — smoke script syntax checked. |
| `git diff --check` | **PASS** — no whitespace errors. |
| `docker build -t krikbuzz-live-acceptance:local .` | **UNTESTED** — Docker CLI is installed, but the Docker Desktop Linux engine was unavailable (`dockerDesktopLinuxEngine` pipe not found). |

The first pytest/build commands were invoked from the repository root, where the backend import path and frontend build script are not configured; they failed there. Rerunning from the respective `backend` and `frontend` directories produced the successful results above. The frontend build initially also reported missing `tsc`; `npm ci` resolved that without changing tracked manifests.

## Required API contract and core requirements

| Item | Status | Evidence |
|---|---|---|
| `GET /api/health` | **PASS** | Live HTTP 200, exact body `{"status":"ok"}`. |
| Signup, login, bearer auth, and fan role | **PASS** | Synthetic signup HTTP 201; login HTTP 200; returned user shape had no password hash; missing and malformed bearer tokens returned 401. Signup sent a `role=admin` field but the server returned `role=fan`. Duplicate signup returned 409. |
| Admin-positive role path | **UNTESTED** | No admin credentials were supplied; no credentials were guessed and the mutating admin route was not called. |
| `GET /api/matches` and demo match | **PASS** | HTTP 200; one `demo` match with a scorecard. |
| `GET /api/matches/demo/balls?since=` | **PASS** | HTTP 200; retained balls were ordered and uniquely sequenced. The full run returned 2,847 balls in seq range 63,345–66,191, with `minRetainedSeq=63,345`. |
| Replay cursor validation | **PASS** | A positive cursor returned only later seqs in order; `since=-1` returned HTTP 200; a large cursor returned an empty list; non-numeric `since` returned 422. |
| Stale replay and resync | **PASS** | Separate read-only probe: `since=1` returned HTTP 200 and `truncated=true`, `minRetainedSeq=63,588`. WebSocket first sent `{"type":"resync","reason":"stale_since",...}` without `seq`, followed by a ball at seq 63,588. |
| WebSocket reconnect ordering | **PASS** | Reconnected from cursor 66,173 and received the expected `[66,174, 66,175, 66,176]` ball seqs in order. |
| 50-client, every ball to every client within 1 s (M3/evaluation criterion) | **UNTESTED** | The bounded sample does not establish this criterion: it timestamps client arrivals on one local monotonic clock, has no ball-generation timestamp, and derives expected seqs from the union of received events, so it cannot detect a ball missed by every client. |
| 50-client observed inter-client arrival spread (partial evidence) | **PASS** | 50/50 sockets connected. For the four seqs observed by at least one client (66,208–66,211), all 50 received each; maximum observed inter-client arrival spread was **0.085 s** during the bounded 8-second sample. This is not ball-generation-to-client latency, and globally missed balls are not detectable. No stalled client was added to the live load. |
| Scorecard from raw balls (M2) | **PASS** | At cycle 273, innings 2, lastSeq 66,191, independently recomputed from 58 raw innings balls: **94/5, 9.0 overs, RR 10.44**; API scorecard matched all checked fields, including legal balls, over/ball, and last six labels. |
| Prediction open window, duplicate, lock, and scoring (M4) | **PASS** | One synthetic fan predicted cycle 273, innings 2, over 11, bucket `6-10` (HTTP 201); duplicate returned 409. A second fan attempting after the first delivery also got 409. Six legal raw deliveries totaled 9 runs (`6-10`); leaderboard awarded the expected **10 points**. Invalid bucket and over returned 422. |
| `GET /api/matches/demo/leaderboard` | **PASS** | HTTP 200 with `leaderboard` and a valid `openWindow`; after scoring, the synthetic predictor appeared with 10 points and one scored prediction. |
| Chat post, moderation, limit, and history (M5) | **PASS** | An abusive blocklist phrase returned 422 and was not stored. Five benign posts were accepted (201); the sixth within the 10-second window returned 429. Chat response/history shapes were checked and chat events carried no ball `seq`. |
| Realtime chat broadcast | **PASS** | Separate single-client live run: synthetic chat post returned 201; matching `type=chat` WebSocket event arrived without a ball `seq`. |
| Ask answer, evidence, and proof | **PASS** | “Who is the top scorer?” returned HTTP 200 with an answer, 10 evidence seqs, and a proof object whose ball seqs existed in the retained raw-ball response. |
| Ask refusal | **PASS** | Weather question returned HTTP 200 with an answer and empty evidence; the response did not echo an injected number. |
| Ask refusal edge cases / Ask rate limit | **UNTESTED live** | Unknown player, “who will win,” prompt injection, and ask throttling were not sent to the live AI service. The backend suite covers those cases locally. |
| `POST /api/matches/demo/simulate` authorization | **PASS** | No-token request returned 401; fan request returned 403. No simulator action ran. |
| Admin-positive simulate path | **UNTESTED** | No admin credentials were provided, and no credentials were guessed. |

### M1–M7 status

| Requirement | Status | Evidence and limits |
|---|---|---|
| M1 Auth and fan-role enforcement | **PASS** | Fan signup/login, role escalation rejection, and 401/403 guards passed live. |
| M1 Admin-positive role path | **UNTESTED** | No admin credentials were provided. |
| M2 Live feed and scorecard | **PASS** | Sequenced retained balls and current scorecard reconciled exactly against raw balls. Live sequence advanced naturally during the test; no manual simulation was triggered. |
| M3 Realtime and reconnect | **UNTESTED** | Replay cursor behavior, stale-cursor resync, and reconnect ordering passed (see their separate PASS rows above). The required “every ball to every client within 1 s” criterion remains untested: 50-client observation showed four seqs seen by at least one client and 0.085 s maximum inter-client arrival spread, but not absolute generation-to-delivery latency or globally missed balls. An earlier `docs/load-test.md` estimate below one second has ±0.545 s clock-offset uncertainty and is not definitive evidence. |
| M4 Predictions and leaderboard | **PASS** | Open-window prediction, duplicate rejection, first-delivery lock, raw-over run bucket, and leaderboard scoring passed. Simultaneous prediction race remains covered by local tests, not live. |
| M5 Fan chat | **PASS** | Five-per-10-second limit, moderation 422, and realtime chat broadcast passed. |
| M6 Ask answers, evidence, and refusals | **PASS** | Live grounded answer/proof and weather refusal passed. Local tests cover additional intents and refusal cases. |
| M6 One commentary line per ball | **UNTESTED** | Live endpoint returned 10 valid items from `llm` and `template` sources. A later snapshot matched 9/10 latest raw balls; the newest lacked commentary at that instant. No eventual-completion claim is made. Local tests cover slow-LLM non-blocking behavior, fallback, and number guards. |
| M7 Live mobile UI sample | **PASS** | UI loaded anonymously and showed scoreboard/feed. Browser viewport was 440×728 CSS px; document scroll width equaled client width (425 px), with no horizontal overflow. |
| M7 Exact 360 px layout and complete accessibility/loading/error flows | **UNTESTED** | Exact 360 px viewport and full keyboard/screen-reader/loading/error flows were not verified live. Local UI tests/build passed. |

## Good-to-have, extras, and bonuses

| Feature | Status | Evidence and limits |
|---|---|---|
| G1 Redis pub/sub across two instances | **FAIL** | No Redis dependency, configuration, or pub/sub implementation was found in the inspected backend/frontend. No two-instance test was attempted. |
| G2 Innings summary | **PASS** | Live summaries endpoint returned 24 items; sampled record had three highlights and `source=template`. Live Feed displayed an innings summary with “3 Highlights.” |
| Catch me up | **UNTESTED live** | Local `catchUp` tests passed; a reconnect/time-away card was not induced in the live UI. |
| Proof-backed Ask API | **PASS** | Live Ask API returned proof seqs that matched retained raw balls. |
| Proof expand/jump-to-ball UI | **UNTESTED** | UI interaction was not exercised live. |
| PWA offline scorecard | **UNTESTED offline behavior** | Live manifest and `sw.js` both returned 200; browser reported an active service-worker controller. No offline/network-disconnection test was performed. Local offline-cache/service-worker tests passed. |
| Voice Ask control availability | **PASS** | Live browser supported `SpeechRecognition` and the Ask tab showed “Ask by voice.” |
| Voice Ask recording/submission | **UNTESTED** | No microphone permission or recording was initiated. |
| Wicket push notifications | **FAIL** | No push/notification implementation was found in the inspected app code. |
| Data saver (SPEC differentiator) | **FAIL** | No text-only/data-saver mode or session KB counter was found in the inspected app code. |
| Google Sign-In runtime configuration | **PASS** | Live `/api/auth/config` returned a configured client ID (value redacted). |
| Google Sign-In credential flow | **UNTESTED** | Google credential/token login was not exercised. |
| Light/dark theme control | **PASS** | Live header exposed the theme switch; local theme and WCAG contrast tests passed. |
| Live theme toggle behavior | **UNTESTED** | The live toggle was not changed. |

## Submission and documentation checklist

| Item | Status | Evidence |
|---|---|---|
| README feature status and AI usage log | **PASS** | Both sections are present in `README.md`. |
| `.env.example` | **PASS** | File exists; values were not read or reproduced. |
| README setup instructions and test accounts | **PASS** | README now has PowerShell setup steps, private `.env` guidance, fan self-signup instructions, and admin account seeding through `ADMIN_EMAIL`/`ADMIN_PASSWORD`. No shared passwords are published, per user choice. |
| `ARCHITECTURE.md` | **PASS** | Documents the implemented runtime/data-flow diagram, schema, replay/reconnect, AI boundaries, trade-offs, and code-evidenced 100,000-fan bottlenecks. |
| Public repository and creation date | **UNTESTED** | Not verified through GitHub metadata. |
| Live link responds to anonymous requests | **PASS** | Anonymous health, match, feed, commentary, and SPA requests succeeded. |
| Exact private/incognito walkthrough | **UNTESTED** | A separate private/incognito browser session was not created. |
| Submission “what you built” text and declaration | **UNTESTED** | These submission fields were not available in the repository or checked. |
| Secret scan / repository history | **UNTESTED** | No history scan was performed. Test tokens/passwords were generated transiently and were not printed or written to the report. |
| 100,000-fan walkthrough capacity | **UNTESTED** | Live load was bounded to 50 clients; no capacity extrapolation is made. |

## Execution notes and production side effects

- The first smoke attempt used an email under `example.invalid`; the API returned 422 for both signup attempts. No account was created in that attempt. The script was corrected to use unique synthetic `example.com` addresses and the comprehensive run then passed.
- The full run created two synthetic fan accounts, one prediction (scored for 10 points), and five accepted smoke chat messages. The separate chat-broadcast run created one synthetic fan account and one accepted chat message. The abusive message was rejected; the sixth rate-limited chat was not stored.
- The auth API exposes no account-delete route, so the three synthetic test accounts, prediction, and six accepted chat rows remain in the live database. No existing user was modified.
- The demo match continued its normal automatic simulation during observation. No simulator/admin endpoint was called, and no deployment configuration or production match state was manually changed.
- The test submitted two Ask questions, five benign chat messages plus one blocked phrase, and one separate chat-broadcast message. Background commentary is automatic; provider-side LLM calls were not observable, and no additional AI requests were made for load or PWA checks.
- During the initial acceptance run, only `backend/tests/live_smoke.py` and this report were changed; that run made no application-code/config changes and no commit or push.
- In the separate follow-up, password-reset application code and documentation were changed. Commits `3076a53` and `7f9b9a3` were pushed to `origin/main`; the verified main head is `7f9b9a3126ee139f8af722d023a7b4451ecefe0a`.
- Follow-up local results: backend **132 passed**, 8 warnings; frontend **43 passed**, 0 failed; production frontend build **passed**.
- The password-reset implementation was tested locally with a fake SMTP transport. Real SMTP delivery and a live password reset remain **UNTESTED**; no production reset request or email was sent. No shared login credentials were added to the repository.
- The active worktree branch is `varshini-r1181-krikbuzz-live-acceptance`.

## Follow-up password-reset changes (local tests; live reset untested)

- Final backend run: `Set-Location backend; python -m pytest -q --tb=no` — **132 passed**, 8 warnings.
- Final frontend run: `Set-Location frontend; node --test tests/*.test.ts` — **43 passed**, 0 failed.
- Final frontend build: `Set-Location frontend; npm run build` — **PASS**.
- The password-reset tests use a fake SMTP transport and cover generic known/unknown responses, stored token hashes, expiry, single-use including concurrent confirmation, rate limits, unavailable SMTP, and password replacement. The two frontend tests cover the request/confirm API payloads and unavailable-mail handling.
- No password-reset request or email was sent to the live service; SMTP delivery remains unconfigured and unverified there.
- One preceding full backend run had a failure in the existing `test_server_restart_resumes_seq_and_state` simulator/commentary-cache test; a focused rerun also failed, while the subsequent full run passed all 132 tests. No simulator/commentary code was changed for the password-reset work.
