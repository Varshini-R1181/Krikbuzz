# Krikbuzz Live

A real-time mobile-first cricket match centre with sequenced replay, over-by-over predictions, fan chat, and grounded AI.

## Live Demo

<https://krikbuzz-igqj.onrender.com>

The live match can be viewed anonymously. Fans can create their own account through **Sign up**; no shared fan or admin password is published.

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

Run the test suites from their respective directories:

```powershell
Set-Location backend
python -m pytest -q
Set-Location ..\frontend
node --test tests/*.test.ts
```

### Local Test Accounts

| Role | How to get one |
|---|---|
| Fan | Sign up with a disposable email and a password you choose. There is no shared fan login. |
| Demo admin | Before first startup, set `ADMIN_EMAIL`, `ADMIN_PASSWORD`, and optionally `ADMIN_NAME` in your private `.env`. Startup seeds that account if it does not already exist. Do not commit or publish the password. |

The public deployment has no published demo-admin credentials. Do not use production credentials as test logins.

## Password Reset Email

The sign-in dialog includes **Forgot password?**. The API sends a random one-time token via Brevo's HTTPS email API (when `BREVO_API_KEY` is set; works on Render Free where SMTP ports are blocked) or SMTP (when `BREVO_API_KEY` is unset) and accepts it at `POST /api/auth/password-reset/confirm`; tokens expire after 30 minutes and are stored as SHA-256 hashes. Reset requests are limited to 10 per IP and 3 per normalized email per 15 minutes; token attempts are limited to 10 per IP per 15 minutes. The request response is generic for known and unknown emails when delivery succeeds. If mail delivery is not configured or fails, the API returns an unavailable response rather than claiming an email was sent. Because access JWTs are stateless, already-issued sessions remain valid until their configured expiry.

On Render Free (recommended), set `BREVO_API_KEY`, `BREVO_FROM` (a verified sender email in Brevo), and optionally `BREVO_FROM_NAME` (defaults to `Krikbuzz Live`) in the server environment. For local dev or paid instances using SMTP instead, set `SMTP_HOST`, `SMTP_PORT` (`587` STARTTLS or `465` SSL/TLS), `SMTP_FROM`, and, when required by the provider, `SMTP_USERNAME` and `SMTP_PASSWORD`. Mail credentials belong only in deployment secrets or a private `.env`; never put them in the frontend or repository. The reset flow is covered with fake/mock transports in tests; live outbound delivery has not been verified on the deployment yet.

## Feature Status and Evidence

The final local run after the password-reset changes passed: backend **132 passed** (8 warnings), frontend **43 passed**, and `npm run build` passed. One preceding backend run had an intermittent failure in the existing simulator/commentary-cache restart test; a repeat full run passed. The live results below are the earlier bounded acceptance run documented in [`docs/test-report.md`](docs/test-report.md); the password-reset feature was not tested against production.

| Capability | Verified status |
|---|---|
| M1 auth and fan-role enforcement | Live fan signup/login and server-side role rejection passed. Admin-positive login/simulation remains untested. |
| M2 live feed and scorecard | Live retained feed and sampled scorecard reconciliation against raw balls passed. |
| M3 replay/reconnect | Replay cursor, stale-cursor resync, and reconnect ordering passed. The exact criterion “every ball to every client within 1 s” is **untested**. The 50-client sample measured **0.085 s observed inter-client arrival spread** across four observed seqs; it did not measure generation-to-client latency or detect balls missed by every socket. |
| M4 predictions and leaderboard | Sample live prediction, lock, raw-over scoring, and leaderboard checks passed. |
| M5 chat | Live moderation rejection, five-per-10-second rate limit, and a chat broadcast passed. |
| M6 AI | A live grounded Ask answer/proof and an out-of-scope refusal passed. One commentary snapshot matched 9/10 recent balls; eventual commentary for every ball remains untested. |
| M7 UI | Live UI loaded at a 440 px viewport without horizontal overflow. Exact 360 px layout and complete keyboard/screen-reader/loading/error flows remain untested. |
| Password reset | Backend API and frontend request wiring pass local tests with fake mail. Real SMTP delivery and live reset remain untested. |
| G1 Redis multi-instance WebSocket hub | Not implemented. |
| G2 innings summary | Live summary response with three highlights and a visible Feed summary card passed. |
| Catch-up card and proof UI | Catch-up logic passed local tests but was not induced live; proof API passed live, while proof expand/jump UI remains untested live. |
| PWA offline scorecard and Voice Ask | Manifest/service worker and voice control were observed live, but actual offline operation and microphone recording/submission remain untested. |
| Wicket push notifications and data-saver mode | Not implemented. |
| Google Sign-In and theme | Google client configuration and theme control were observed live; credential login and live toggle behavior remain untested. |

These statuses are evidence-scoped; a local unit test or a visible control is not treated as proof of live end-to-end behavior.

## Optional Google Sign-In
Set `GOOGLE_CLIENT_ID` (your public OAuth 2.0 Web Client ID; no client secret is needed) on the server. The frontend reads it at runtime from `GET /api/auth/config`, so Docker builds do not need the variable at build time. When unset, the Google button is hidden and Google origins are omitted from CSP.

## History Retention Limit
To keep database storage bounded, the server retains the **last 12 cycles** of `demo` balls (older cycles are pruned on rollover; sequence numbers never reset). If a client reconnects with a `since` cursor older than the retained history (`since < minRetainedSeq - 1`), the API sets `truncated: true` and the WebSocket sends a `{"type": "resync", "reason": "stale_since", "minRetainedSeq": ...}` event so the UI reloads the latest match feed and shows a notice.

## AI Usage Log
| Phase | Tool | Task | What I checked or changed |
|---|---|---|---|
| Phase 3 | Antigravity | Built predictions window, DB unique lock, idempotent over scoring, leaderboard endpoint, and Phase 3 edge-case tests | Checked between-over window (1.6 -> 2.1), wide-at-start lock, bucket boundaries (5/6/10/11), concurrent duplicate 201/409, all-out partial-over scoring, and loop restart cycle 2 rollover via pytest |
| Phase 4 | Antigravity | Built 360px mobile UI (sticky scoreboard, Feed, Predict, Table, Auth modal), dark-navy theme with 44px targets, and WS client with exponential backoff, jitter, and seq deduplication | Verified backoff/jitter, duplicate/out-of-order seq suppression, non-ball ignore, text labels for wickets/boundaries/extras via Node tests, plus TypeScript build and Vite bundle |
| Phase 5 | Antigravity | Built LLM adapter (Gemini/Groq), atomic sliding-window rate limiter (5/10s), EN/Hinglish + 2s LLM moderation, chat REST/WS broadcast, and ChatTab UI | Tested sequential & parallel 429 burst, empty/long/XSS/abuse 422, LLM block/timeout/error fallback, and chat WS messages without seq via pytest |
| Phase 6 | Antigravity | Built background commentary worker (signature cache, daily cap, number check, template fallback), intent-only Ask engine with evidence seqs, AskTab UI, and live commentary in FeedTab | Tested non-blocking slow LLM, cache/cap/hallucinated-number fallback, all 8 Ask intents, refusal tests (unknown player, weather, who will win, prompt injection), Ask 429/422, and WS commentary without seq |
| Voice Ask | Antigravity | Added Web Speech API mic input to AskTab (accessible button, "Listening..." state, transcript placed in input for review, permission/no-speech/network error messages, hidden on unsupported browsers) | Verified detection, error mapping, transcript trimming/length clamp via Node unit tests and clean TypeScript + Vite build (no backend changes) |
| PWA Offline Scorecard | Antigravity | Added manifest, 192/512 PNG icons, network-first app-shell service worker (excluding API/WS/POST), `offlineCache.ts` device snapshot, "Offline, last updated <time>" banner, and `no-cache` headers on `sw.js`/`index.html` | Verified snapshot persistence, cursor never advancing from cached summary, zero-duplicate replay catch-up, SW cache exclusions, and FastAPI `no-cache` headers via Node tests, pytest, and Vite build |
| Innings Summary | Antigravity | Added `innings_summaries` table, `summaries.py` (3 code-selected highlights, validator rejecting unsupported numbers/words/milestones/names, restart & identical-cycle content reuse), non-blocking trigger in `simulator.py`, `GET /api/matches/:id/summaries`, and `FeedTab` summary card | Tested highlight math, grounding rejections, template fallback on bad LLM/cap hit, 0 extra LLM calls across restarts and identical cycle 2, non-blocking simulator delivery, and WS event without `seq` |
| Google Sign-In | Antigravity | Added `google_auth.py` (`google-auth` ID token verifier), `GET /api/auth/config`, `POST /api/auth/google`, conditional GIS CSP, lazy GIS script loader + button in `AuthModal` (hidden when unset), and `GOOGLE_CLIENT_ID` in `.env.example` | Tested mocked signature/audience/issuer/expiry/unverified-email rejections, new `fan` role, no auto-link to password accounts (409), returning Google sign-in, disabled 503 mode, runtime config, conditional CSP, and SW exclusions |
| Show me the proof | Antigravity | Added optional `proof` builder in `ask.py` (capped at 12 newest-first balls with true total, exact innings scoping, wicket-first bowling order), expandable proof UI in `AskTab.tsx` (no seq numbers, cleared on new question), and scroll/highlight jump in `FeedTab.tsx` | Verified proof balls reproduce answer totals across intents including wides, no-balls, byes, leg-byes, and run outs; refusals omit proof; existing Ask contract tests pass |
| Password reset | Copilot | Added email-verified reset request and confirmation APIs, SHA-256-only token storage, expiry, single-use atomic consume, in-memory rate limits, configurable SMTP STARTTLS transport, and sign-in UI | Backend tests use a fake SMTP transport; frontend API wiring is tested and production build passes. Real SMTP and live reset remain untested. |
