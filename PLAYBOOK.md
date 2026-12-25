# Playbook

## Setup (30 min)
1. New public GitHub repo (created after 21 Dec). Add BRIEF.md (the full brief), SPEC.md and .gitignore with .env.
2. Create Supabase database, Render service and LLM API key. Keys go only in .env and Render.
3. Add AGENTS.md:
> Read BRIEF.md and SPEC.md first. Do one phase at a time. Plan before coding. Write tests with each feature and run them. Never commit secrets. Never change required endpoints. Don't say something works without showing test output. Keep code simple enough for a student to explain.

## Schedule
| By | Done |
|---|---|
| Fri night | Phases 1-2, deployed |
| Sat noon | Phases 3-4 |
| Sat night | Phases 5-6, all mandatory features live |
| Sun noon | Extras, in SPEC order |
| Sun 6 PM | Code freeze, docs, load test |
| Sun 9 PM | Submit |

## Antigravity prompts (one per phase, commit after each)
1. "Phase 1: project skeleton, schema, auth and roles, health, Dockerfile. Serve the built frontend from FastAPI. Tests for SPEC section 4."
2. "Phase 2: scorecard function, simulator, balls replay, WebSocket hub (sections 5-6). Test reconnect with no gaps or duplicates and a stalled client."
3. "Phase 3: predictions, scoring, leaderboard, with concurrency and lock tests."
4. "Phase 4: mobile UI from section 8: scoreboard, feed, predict, leaderboard, login."
5. "Phase 5: chat with rate limit and moderation, plus UI."
6. "Phase 6: commentary and Ask from section 7, with refusal tests."
7. "Extra N from SPEC section 9 only. Don't break existing tests."

## Copilot prompts (save credits for these)
- Review: "Compare this code with BRIEF.md. List failing or risky requirements with file and line. Don't edit yet."
- Security: "Find auth bypasses, secrets, injection, XSS and race conditions."
- Load test: "Write scripts/load_test.py: 50 WebSocket clients against a given URL; report missed, duplicate and out-of-order seqs and p50/p95/max delivery delay using a server sentAt field. Then test reconnect with since."
- Learning: "Explain this file, then ask me three hard questions about it."

## After every phase
Run tests, try it on your phone, commit, push, check the live link. If an agent fails twice on a bug, paste the exact error into the other tool.

## Docs
- README.md: the pitch, live link, setup, .env.example, test logins (a fan and a demo admin with a password used nowhere else), feature status (only what you've tested), AI usage log (tool, task, what you checked or changed).
- ARCHITECTURE.md: diagram, data model, reconnect sequence, AI guardrails, trade-offs (one instance, template Ask, free tiers, 3-cycle retention).

## Walkthrough answers (confirm they match your code)
- **Missed balls:** client sends last seq; server buffers live balls, replays from the database, then flushes without duplicates.
- **Invented stats:** the model only picks an intent; code computes and writes the numbers; otherwise it refuses.
- **100,000 fans:** first the single process (connections, memory, fan-out CPU and bandwidth). Then reconnect storms on the database. Fix with several WebSocket nodes behind a load balancer, Redis pub/sub, a recent-ball cache, jittered backoff and batched chat.

## Draft for "What you built" (edit to match reality)
Krikbuzz Live: a mobile match centre that never loses a ball on bad networks. Sequenced replay with a catch-me-up card, over-by-over predictions, moderated chat. Ask the match answers from stored balls and shows which ones.

## Before submitting
- Incognito and phone on mobile data; laptop closed for an hour, link still works.
- Load test passes on the live URL.
- No secrets in git history.
- Required endpoints checked one by one.
- You can explain every file you submit.
