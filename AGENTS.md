# AGENTS.md

Read `BRIEF.md` and `SPEC.md` first. `BRIEF.md` is the source of truth and wins any conflict.

## Rules
- Do one phase at a time.
- Plan before coding.
- Write tests with each feature and run them.
- Never commit secrets.
- Never change required endpoints or response shapes from `BRIEF.md`.
- Don't say something works without showing test output.
- Keep code simple enough for a student to explain.

## After Each Phase
- Run tests.
- Try the app on mobile / 360 px viewport where applicable.
- Commit and push changes.
- Verify on the live link.
- Keep `README.md` feature status accurate (only mark what has been tested).

## Build Order
1. Phase 1: project skeleton, schema, auth and roles, health, Dockerfile, serve built frontend from FastAPI, tests for SPEC section 4.
2. Phase 2: scorecard function, simulator, balls replay, WebSocket hub (SPEC sections 5-6), reconnect and stalled-client tests.
3. Phase 3: predictions, scoring, leaderboard, concurrency and lock tests.
4. Phase 4: mobile UI (SPEC section 8): scoreboard, feed, predict, leaderboard, login.
5. Phase 5: chat with rate limit and moderation, plus UI.
6. Phase 6: commentary and Ask (SPEC section 7), with refusal tests.
7. Extras (only after M1-M7 pass on the live link, in SPEC section 9 order).
