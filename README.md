# Krikbuzz Live

A real-time mobile-first cricket match centre with sequenced replay, over-by-over predictions, fan chat, and grounded AI.

## Feature Status
- [x] Phase 1: Skeleton, DB schema, auth & roles, health, Dockerfile, SPA serving (tested locally)
- [x] Phase 2: Pure scorecard, looping T20 simulator, balls replay, WebSocket hub, 50-client load test (tested locally)
- [x] Phase 3: Over-run predictions, server-side locking, idempotent scoring, leaderboard (tested locally)
- [x] Phase 4: Mobile UI (sticky scoreboard, feed, predict, leaderboard, login, backoff WS client) (tested locally)
- [x] Phase 5: Fan chat with rate limit (5/10s), EN/Hinglish blocklist + LLM moderation, and Chat UI (tested locally)
- [x] Phase 6: Background AI commentary (cache, daily cap, template fallback) and grounded Ask the match (tested locally)
- [x] Extra (Voice Ask): Web Speech API mic input in Ask the match (review before send, error handling, hidden when unsupported; unit-tested + built)
- [x] Extra (PWA Offline Scorecard): Installable manifest + icons, network-first app-shell service worker (excludes `/api/*`, `/ws`, and non-GET), device snapshot with "Offline, last updated <time>" banner, and duplicate-free `since=seq` catch-up (unit-tested + built)
- [x] Extra (Innings Summary): Code-selected 3-highlight summary at innings end (top scorer, best bowler, biggest over), strict grounding validation, Gemini phrasing + template fallback, DB reuse across restarts/identical cycles, background generation, and Feed card without ball `seq` (tested locally + built)
- [x] Extra (Google Sign-In): Optional Sign in with Google using `GOOGLE_CLIENT_ID` (no client secret needed), runtime `GET /api/auth/config`, server-side ID token verification (`POST /api/auth/google`), `role="fan"` for new Google users, no auto-linking to password accounts, button hidden when unconfigured, conditional CSP (tested locally + built)
- [x] Extra (Show me the proof): Optional `proof` object on `POST /api/matches/:id/ask` (summary, true total, up to 12 newest-first balls scoped to the same cycle/innings), expandable accessible proof panel in `AskTab` with no seq numbers, jump-to-ball scroll & highlight in `FeedTab`, and older-than-feed notice (tested locally + built)
- [x] Extra (Light/dark theme): System color-scheme default, persisted explicit choice, accessible header toggle, prepaint bootstrap, and WCAG AA contrast checks for text and controls (unit-tested + built)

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
