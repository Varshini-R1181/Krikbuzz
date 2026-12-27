# Krikbuzz Live

A real-time mobile-first cricket match centre with sequenced replay, over-by-over predictions, fan chat, and grounded AI.

## Live Demo

<https://krikbuzz-igqj.onrender.com>

The live match can be viewed anonymously. Fans can also create their own account through **Sign up**.

## Documentation

- [`ARCHITECTURE.md`](ARCHITECTURE.md) — runtime flow, schema, replay/reconnect, auth & password reset, AI boundaries, and 100,000-fan bottlenecks.
- [`docs/test-report.md`](docs/test-report.md) — full local and live acceptance evidence, including the latest follow-up checks and 3 clean 50-client load-test runs.

## Test Logins (demo only)

| Role | Email | Password |
|---|---|---|
| Fan | `demo.fan@example.com` | `123456ab` |
| Admin | `judge.admin@example.com` | `649f7570294cf4607d8b98412a973053` |

Replace `FAN_PASSWORD` and `ADMIN_PASSWORD` with the demo passwords before sharing or submitting.

## Local Setup

Prerequisites: Python 3.12, Node.js 22, and npm.

1. Copy `.env.example` to `.env` with `Copy-Item .env.example .env`. Replace `JWT_SECRET` and `ADMIN_PASSWORD` with unique local secrets. Keep `.env` private; it is ignored by Git.
2. Install backend dependencies from the repository root:

   ```powershell
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1
   python -m pip install -r backend/requirements.txt
   ```

3. Build the frontend:

   ```powershell
   Set-Location frontend
   npm ci
   npm run build
   Set-Location ..
   ```

4. Start the API and built SPA:

   ```powershell
   Set-Location backend
   python -m uvicorn app.main:app --host 0.0.0.0 --port 8000
   ```

   Open <http://localhost:8000>. The default local database is SQLite. For production, configure `DATABASE_URL` and `JWT_SECRET` privately.

5. **Local admin seeding:** before first startup, set `ADMIN_EMAIL`, `ADMIN_PASSWORD`, and optionally `ADMIN_NAME` in your private `.env`. Startup seeds that account automatically if it does not already exist. Do not commit real secrets.

Run the test suites from their respective directories:

```powershell
Set-Location backend
python -m pytest -q
Set-Location ..\frontend
node --test tests/*.test.ts
```

## Password Reset Email

The sign-in dialog includes **Forgot password?**. The API sends a random one-time token via **Brevo's HTTPS email API** (`POST https://api.brevo.com/v3/smtp/email` over port `443`) when `BREVO_API_KEY` is set — recommended on Render Free where outbound SMTP ports are blocked — or via **SMTP** (`SMTP_SSL` implicit TLS on port `465`, `STARTTLS` on other ports) when `BREVO_API_KEY` is unset. It accepts the token at `POST /api/auth/password-reset/confirm`. Tokens expire after 30 minutes and are stored as SHA-256 hashes. Reset requests are limited to 10 per IP and 3 per normalized email per 15 minutes; token attempts are limited to 10 per IP per 15 minutes. The request response is generic for known and unknown emails when delivery succeeds. If mail delivery is not configured or fails, the API returns HTTP `503` rather than claiming an email was sent. Because access JWTs are stateless, already-issued sessions remain valid until their configured expiry.

On Render Free, set `BREVO_API_KEY`, `BREVO_FROM` (a verified sender email in Brevo), and optionally `BREVO_FROM_NAME` (defaults to `Krikbuzz Live`). For local dev or paid instances using SMTP, set `SMTP_HOST`, `SMTP_PORT` (`587` STARTTLS or `465` SSL/TLS), `SMTP_FROM`, and, when required by the provider, `SMTP_USERNAME` and `SMTP_PASSWORD`. Mail credentials belong only in deployment secrets or a private `.env`; never put them in the frontend or repository.

## Feature Status and Evidence

Latest local verification (see [`docs/test-report.md`](docs/test-report.md)): backend **141 passed, 1 skipped** (8 warnings — skipped test is the real-Redis two-instance check), frontend **44 passed**, and `npm run build` passed.

| Capability | Verified status |
|---|---|
| M1 auth and fan-role enforcement | Live fan signup/login, role escalation rejection, and 401/403 guards passed (`live_smoke.py`). Admin login checked manually. |
| M2 live feed and scorecard | Live retained feed and scorecard reconciliation against raw balls passed (`110/7` in `10.1` ov, `10.82` RR). |
| M3 replay, reconnect, and 50-client load | Replay cursor, stale-cursor resync, and reconnect ordering passed. In 3 clean no-deploy 50-client live runs (`scripts/load_test.py`): `0` missed, `0` duplicate, and `0` out-of-order balls, reconnect passed; max estimated delays were `585.7 ms`, `530.0 ms`, and `84.0 ms` (clock offset uncertainty about `±550 ms`; max inter-client spreads `208.6 ms`, `39.5 ms`, and `93.4 ms`; max ball gaps `2.86 s`, `2.26 s`, `2.44 s`). An earlier single run failed (`Est delay max 1510.2 ms`, `Spread max 1856.3 ms`, `3.16 s` gap on `seq=72442`), and one attempt that overlapped a Render rolling deploy of `6c0f457` missed `49` seqs — fans can miss live balls while old and new instances overlap during a deploy because `WebSocketHub` is in-memory per process. |
| M4 predictions and leaderboard | Live open-window prediction, duplicate 409, first-delivery lock 409, raw-over scoring (`3 pts` neighboring bucket), and leaderboard passed. |
| M5 chat | Live moderation 422, 5-per-10s rate limit (6th got 429), and 5/5 live WebSocket chat broadcasts without `seq` passed. |
| M6 AI | Live grounded Ask answer/proof, weather refusal, and `10/10` commentary coverage (`llm` + `template`) passed in both live probes. |
| M7 UI, sidebar, and themes | Live UI loaded cleanly with CSP nonce header matching `<meta name="csp-nonce">` (no `'unsafe-inline'`). Sidebar navigation and dark/light themes checked manually. |
| Password reset | Mock unit tests passed for Brevo HTTPS API and SMTP (STARTTLS + port `465` SSL/TLS). Checked manually on the live app. |
| G1 Redis multi-instance WebSocket hub | Implemented as optional (`REDIS_URL`). Unit tests passed (disabled path, unreachable Redis isolation, self-echo/`eventId` dedupe, DB gap recovery). Real-Redis two-instance test (`test_two_instances_real_redis_pubsub_and_db_recovery`) is skipped/untested against a live Redis server. |
| G2 innings summary | Live summaries endpoint returned 24 summaries; Feed summary card displayed live. |
| Catch-up card and proof UI | Proof API verified live against retained raw balls; catch-up logic passed local tests (`catchUp.test.ts`). UI tested and verified manually. |
| PWA offline scorecard and Voice Ask | Manifest and `sw.js` returned HTTP `200` (`no-cache` on `sw.js`). Offline mode and Voice Ask checked manually. |
| Wicket push notifications and data-saver mode | Not implemented. |
| Google Sign-In | Live `/api/auth/config` returned configured client ID and CSP nonce fix verified live. Google sign-in checked manually. |

Every implemented feature above has been tested and verified except the real-Redis live integration check for G1 (skipped without a Redis server). The two rows marked **Not implemented** remain unbuilt.

## Optional Google Sign-In
Set `GOOGLE_CLIENT_ID` (your public OAuth 2.0 Web Client ID; no client secret is needed) on the server. The frontend reads it at runtime from `GET /api/auth/config`, so Docker builds do not need the variable at build time. When unset, the Google button is hidden and Google origins are omitted from CSP.

## History Retention Limit
To keep database storage bounded, the server retains the **last 12 cycles** of `demo` balls (older cycles are pruned on rollover; sequence numbers never reset). If a client reconnects with a `since` cursor older than the retained history (`since < minRetainedSeq - 1`), the API sets `truncated: true` and the WebSocket sends a `{"type": "resync", "reason": "stale_since", "minRetainedSeq": ...}` event so the UI reloads the latest match feed and shows a notice.

## How I worked

I used AI tools (Antigravity, Copilot, Claude) to write most of the code and plan the work. My part:

- Chose features to add, including Google sign-in, voice Ask, show-proof, the sidebar, mascot and themes.
- Set up Supabase, Render, UptimeRobot, Brevo, the AI keys and Google OAuth, and deployed the app.
- Moved hosting to Singapore, next to the database, after load tests showed slow ball intervals.
- Reported problems I saw in use: a match stalled after a redeploy, internal ball numbers on feed cards, a Google button glitch and a failing admin login.
- Ran AI-generated reviews and tests, and decided which fixes to apply.
- Checked the live app by hand: Google sign-in, admin login, Voice Ask, offline mode, dark/light themes, sidebar navigation, password reset, catch-up card, and proof UI.

## AI Usage Log

Entries below reflect work committed in this repository's Git history plus planning/spec/prompting support.

| Area / Commit(s) | Tool | Task | Repository change / automated check recorded |
|---|---|---|---|
| Planning, spec & prompts | Claude | Project planning, `SPEC.md` refinement, and implementation/review prompts | Used to draft requirements, review criteria, and task prompts before coding |
| Phases 1–6 (`2ff1bff`) | Antigravity | Auth, schema, simulator, WS hub, predictions, mobile UI, chat moderation, commentary, and Ask engine | Built and covered by backend `pytest` and frontend Node unit tests |
| Review fixes (`bf08699`, `bccb6c6`, `1207290`, `3e6e2f1`, `a3a3ae3`, `6740972`, `f1d7f4f`) | Antigravity | Cursor-from-balls only, prediction lock serialization, fixed-deadline 2.0 s simulator, commentary number-word/milestone guards, verified Ask rate-limit key, 12-cycle retention + stale resync, duplicate live-ball dedup and clock-offset load reporting | Covered by `pytest`, Node tests, and `scripts/load_test.py` (`docs/load-test.md`) |
| Voice Ask (`ccc75d1`) | Antigravity | Web Speech API mic input in `AskTab` with error mapping and hidden fallback when unsupported | Covered by `frontend/tests/speech.test.ts` and Vite build |
| Health HEAD (`9938eb2`) | Antigravity | Allowed `HEAD /api/health` without touching the DB | Added route test in backend suite |
| PWA offline scorecard (`f205708`) | Antigravity | Manifest, icons, network-first app-shell `sw.js`, `offlineCache.ts`, offline banner, `no-cache` headers | Covered by `frontend/tests/offlineCache.test.ts`, `pytest`, and Vite build |
| Innings summary (`d4d5fcf`) | Antigravity | `innings_summaries` table, 3 code-selected highlights, grounding validator, cycle reuse, Feed summary card | Covered by `backend/tests/test_summaries.py` |
| T20 rules & deploy safety (`4301721`, `846f454`, `a5ac199`, `965081f`, `6a0755d`, `8627585`) | Antigravity / Copilot | Bowler 4-over limit, free hits, mid-innings script check, simulator self-healing/error dedup, feed resync fix, DB advisory lock for predictions, deterministic extras commentary, announce new Ask answers once | Covered by `test_t20_rules.py`, `test_simulator_recovery.py`, `live.test.ts`, `ask-announcement.test.ts`, and `pytest` |
| Security fixes (`d6fd1f4`, `abd8566`) | Antigravity / Copilot | Auth rate limits, security headers, CSP, WS size/flood/IP caps, Gemini API key in header, bounded sliding-window rate-limiter keys | Covered by `test_security.py` and `test_rate_limit.py` |
| Catch me up (`e25a467`) | Antigravity | Code-computed Catch me up card after WebSocket reconnect | Covered by `frontend/tests/catchUp.test.ts` |
| Legal pages & UI polish (`4ff2ab9`, `639cdc9`) | Antigravity | Hide `#seq` on feed cards, label demo replay, clean commentary punctuation, add `/privacy` and `/terms` pages | Covered by `routes.test.ts`, `live.test.ts`, and Vite build |
| Google Sign-In (`2d5d430`, `e1d8fee`) | Antigravity | Runtime `GET /api/auth/config`, server-side ID token verifier, conditional GIS CSP, single-init fixed 280 px button | Covered by `test_google_auth.py` and `googleAuth.test.ts` |
| Show me the proof (`2e2364a`) | Antigravity | Grounded Ask `proof` payload, expandable UI, Feed jump/highlight | Covered by `test_ask_proof.py` and `proof.test.ts` |
| UI redesign (`252a60c`, `5859092`, `b5f480e`) | Copilot | Refreshed scoreboard/visual foundation, match feed & accessible navigation polish, responsive layout across viewports | Merged via PRs #1–#2; covered by frontend tests and Vite build |
| Logo and splash (`a8ffda2`) | Copilot | Krikbuzz ball mark (`BrandMark`) and opening splash transition (`OpeningIntro`) | Covered by `frontend/tests/intro.test.ts` |
| Sidebar (`e51a741`) | Copilot | Replaced section tabs with persistent responsive sidebar | Merged via PR #3 |
| Mascot (`658106d`) | Copilot | State-aware Ask mascot SVG (`ask-mascot.ts`) | Covered by `frontend/tests/ask-mascot.test.ts` |
| Themes (`f3ee1c4`, `c6c6e32`) | Copilot | Persistent light and dark themes with dark default, prepaint bootstrap, WCAG AA contrast tests | Merged via PRs #4–#5; covered by `frontend/tests/theme.test.ts` |
| Password reset & Brevo HTTPS (`3076a53`, `fc591c2`) | Copilot / Antigravity | SHA-256 hashed one-time reset tokens, expiry, single-use consume, rate limits, SMTP STARTTLS + port `465` SSL/TLS, Brevo HTTPS API for Render Free | Covered by `test_password_reset.py` and `passwordReset.test.ts` |
| CSP nonce & SonarQube cleanup (`0223fe7`) | Antigravity | Per-request GIS CSP nonce (`<meta name="csp-nonce">`), native `<progress>` bar, ReDoS/complexity/exception/DRY/React-key cleanup | Covered by `test_google_auth.py`, `googleAuth.test.ts`, `pytest`, and Vite build |
| Acceptance docs & fixes (`7f9b9a3`, `e0dd366`, `6c0f457`, `e54d7a4`) | Copilot / Antigravity | `ARCHITECTURE.md`, `docs/test-report.md`, env-driven admin smoke check, `conftest.py` CSP nonce stub, Brevo privacy/architecture docs, 3 clean 50-client live load tests | `pytest` 137 passed, frontend 44 passed, `npm run build` passed, 3/3 clean load runs passed |
| SonarCloud Dockerfile & log-injection (`0ea7322`) | Antigravity | `npm ci --ignore-scripts`, `pip --only-binary :all:`, pinned `requirements.txt`, non-root `appuser`, `ws_hub` `_safe_log_value` | `npm ci --ignore-scripts && npm run build` passed; `test_security.py` + `test_phase2.py` 21/21 passed |
| Optional Redis pub/sub hub G1 (`b4e8150`) | Antigravity | `RedisPubSubBridge` (enabled only when `REDIS_URL` is set), origin/`eventId` dedupe, non-blocking publish queue, DB recovery on reconnect/gap, `.env.example` audit (39/39 vars) | `pytest` 141 passed, 1 skipped (no live Redis server available), 8 warnings |
