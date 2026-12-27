import asyncio
import json
import math
import time
from pathlib import Path

import httpx
import pytest
from sqlalchemy import select

from app.ask import ask_the_match
from app.commentary import (
    CommentaryWorker,
    template_commentary,
    validate_commentary_line,
)
from app.config import Settings
from app.cricket import DEMO_MATCH_ID, TEAM_A, TEAM_B
from app.demo_match import (
    DEMO_MATCH_SCRIPT,
    build_demo_match_script,
    delivery_content_key,
)
from app.llm import LLMClient, ProviderBudget
from app.models import Ball, CommentaryCache
from app.moderation import moderate_chat_message


def _make_settings(tmp_path: Path, **overrides) -> Settings:
    base = dict(
        env="test",
        database_url=f"sqlite+aiosqlite:///{(tmp_path / 'routing.db').as_posix()}",
        jwt_secret="x" * 32,
        jwt_expire_minutes=60,
        admin_email="",
        admin_password="",
        admin_name="Admin",
        frontend_dist_dir=tmp_path / "dist",
        enable_simulator=False,
        groq_api_key="test-groq-key",
        groq_model="openai/gpt-oss-20b",
        gemini_api_key="test-gemini-key",
        gemini_model="gemini-3.5-flash-lite",
        groq_daily_cap_ask=10,
        groq_daily_cap_moderation=10,
        gemini_daily_cap_ask=10,
        gemini_daily_cap_moderation=10,
        gemini_daily_cap_commentary=25,
        groq_rpm=30,
        gemini_rpm=30,
        commentary_batch_size=20,
    )
    base.update(overrides)
    return Settings(**base)


def _groq_json_response(content: str, status_code: int = 200) -> httpx.Response:
    if status_code != 200:
        return httpx.Response(status_code, json={"error": "forced failure"})
    return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})


def _gemini_json_response(content: str, status_code: int = 200) -> httpx.Response:
    if status_code != 200:
        return httpx.Response(status_code, json={"error": "forced failure"})
    return httpx.Response(
        200,
        json={"candidates": [{"content": {"parts": [{"text": content}]}}]},
    )


async def test_ask_and_moderation_route_groq_first_then_gemini_on_error_and_429(tmp_path: Path):
    calls: list[tuple[str, dict]] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        if "api.groq.com" in str(request.url):
            calls.append(("groq", body))
            # Force 429 on Groq.
            return _groq_json_response("", status_code=429)
        calls.append(("gemini", body))
        if "BLOCK" in body["system_instruction"]["parts"][0]["text"]:
            return _gemini_json_response("BLOCK")
        return _gemini_json_response('{"intent": "partnership", "player": null}')

    settings = _make_settings(tmp_path)
    llm = LLMClient(settings, transport=httpx.MockTransport(handler))

    # Moderation: Groq 429 -> Gemini BLOCK, AND Groq payload uses reasoning_effort="low" for gpt-oss.
    verdict = await llm.moderate_text("sneaky insult", timeout_seconds=2.0)
    assert verdict is False
    assert [name for name, _ in calls] == ["groq", "gemini"]
    assert calls[0][1]["reasoning_effort"] == "low"

    # Ask: Groq 429 -> Gemini returns intent JSON.
    calls.clear()
    intent = await llm.classify_intent("how are these two going together?", list(TEAM_A.players))
    assert intent == {"intent": "partnership", "player": None}
    assert [name for name, _ in calls] == ["groq", "gemini"]
    assert calls[0][1]["reasoning_effort"] == "low"


async def test_moderation_500_fallback_timeout_under_2s_and_blocklist(tmp_path: Path):
    # Force Groq HTTP 500 -> Gemini ALLOW.
    async def groq_500_handler(request: httpx.Request) -> httpx.Response:
        if "api.groq.com" in str(request.url):
            return _groq_json_response("", status_code=500)
        return _gemini_json_response("ALLOW")

    llm_500 = LLMClient(_make_settings(tmp_path), transport=httpx.MockTransport(groq_500_handler))
    allowed, _ = await moderate_chat_message("Good bowling!", llm_500)
    assert allowed is True

    # Force BOTH providers to hang past 2s -> finishes inside ~2s and blocklist still applies!
    async def hang_handler(request: httpx.Request) -> httpx.Response:
        await asyncio.sleep(5.0)
        return _groq_json_response("ALLOW")

    llm_hang = LLMClient(_make_settings(tmp_path), transport=httpx.MockTransport(hang_handler))
    t0 = time.monotonic()
    allowed_benign, _ = await moderate_chat_message("Great game today!", llm_hang, timeout_seconds=2.0)
    elapsed = time.monotonic() - t0
    assert allowed_benign is True
    assert elapsed <= 2.3

    allowed_abuse, reason = await moderate_chat_message("Total chutiya move", llm_hang, timeout_seconds=2.0)
    assert allowed_abuse is False
    assert reason is not None


async def test_ask_common_intents_use_zero_llm_calls_and_non_common_falls_back(tmp_path: Path):
    calls: list[str] = []

    async def fail_both_handler(request: httpx.Request) -> httpx.Response:
        provider = "groq" if "api.groq.com" in str(request.url) else "gemini"
        calls.append(provider)
        return httpx.Response(500, json={"error": "down"})

    llm = LLMClient(_make_settings(tmp_path), transport=httpx.MockTransport(fail_both_handler))
    sample_balls = [
        Ball(seq=1, match_id=DEMO_MATCH_ID, cycle=1, innings=1, over=1, ball_in_over=1, striker=TEAM_A.players[0], non_striker=TEAM_A.players[1], bowler=TEAM_B.players[6], runs_bat=4, extra_runs=0, legal=True),
        Ball(seq=2, match_id=DEMO_MATCH_ID, cycle=1, innings=1, over=1, ball_in_over=2, striker=TEAM_A.players[0], non_striker=TEAM_A.players[1], bowler=TEAM_B.players[6], runs_bat=6, extra_runs=0, legal=True),
    ]

    for q in ("Who is the top scorer?", "What is the score?", "What is the run rate?"):
        res = await ask_the_match(q, DEMO_MATCH_ID, sample_balls, llm_client=llm)
        assert res["evidence"]

    # Common intents MUST make literally zero LLM calls.
    assert calls == []

    # Non-common wording tries Groq -> Gemini -> both fail -> local fallback still answers!
    res_fallback = await ask_the_match("What happened in the last over?", DEMO_MATCH_ID, sample_balls, llm_client=llm)
    assert "10 runs" in res_fallback["answer"]
    assert calls == ["groq", "gemini"]


async def test_commentary_routes_gemini_only_never_groq(tmp_path: Path):
    calls: list[str] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        provider = "groq" if "api.groq.com" in str(request.url) else "gemini"
        calls.append(provider)
        return _gemini_json_response("", status_code=429)

    llm = LLMClient(_make_settings(tmp_path), transport=httpx.MockTransport(handler))
    batch = list(DEMO_MATCH_SCRIPT[:5])
    result = await llm.generate_commentary_batch(batch)
    assert result == {}
    assert calls == ["gemini"]  # NEVER falls back to Groq for commentary.


def test_separate_daily_caps_per_provider_task_and_rpm_limits():
    budget = ProviderBudget(
        daily_caps={
            ("groq", "ask"): 2,
            ("groq", "moderation"): 1,
            ("gemini", "ask"): 2,
            ("gemini", "commentary"): 1,
        },
        rpm_limits={"groq": 2, "gemini": 10},
    )

    # Exhaust groq:moderation (cap 1) -> groq:ask still has room under RPM=2.
    assert budget.consume("groq", "moderation") is True
    assert budget.can_use("groq", "moderation") is False
    assert budget.consume("groq", "ask") is True

    # Now Groq RPM (2/min) is full, so another groq:ask is blocked while gemini:ask stays open.
    assert budget.can_use("groq", "ask") is False
    assert budget.consume("gemini", "ask") is True

    # Exhaust gemini:commentary (cap 1) -> gemini:ask still works independently.
    assert budget.consume("gemini", "commentary") is True
    assert budget.can_use("gemini", "commentary") is False
    assert budget.consume("gemini", "ask") is True


def test_fixed_seeded_demo_match_is_deterministic():
    s1 = build_demo_match_script()
    s2 = build_demo_match_script()
    assert len(s1) > 100
    assert s1 == s2
    assert [delivery_content_key(b) for b in s1] == [delivery_content_key(b) for b in s2]


def test_validate_commentary_line_matches_ball_outcome_and_players():
    dot = {"innings": 1, "over": 1, "ball_in_over": 1, "striker": "Aarav Sharma", "bowler": "Yash Gupta", "runs_bat": 0, "extra_type": None, "extra_runs": 0, "wicket_type": None}
    four = {**dot, "runs_bat": 4}
    wide = {**dot, "extra_type": "wide", "extra_runs": 1, "legal": False}
    wicket = {**dot, "wicket_type": "bowled", "player_out": "Aarav Sharma"}

    assert validate_commentary_line("Tight dot ball from Yash Gupta to Aarav Sharma.", dot) is True
    assert validate_commentary_line("FOUR! Aarav Sharma smashes Yash Gupta past cover.", dot) is False  # wrong outcome
    assert validate_commentary_line("WICKET! Yash Gupta dismisses Aarav Sharma!", dot) is False  # false wicket
    assert validate_commentary_line("FOUR! Aarav Sharma drives it cleanly.", four) is True
    assert validate_commentary_line("Single taken by Aarav Sharma.", four) is False  # missing FOUR
    assert validate_commentary_line("Wide ball drifted down leg by Yash Gupta.", wide) is True
    assert validate_commentary_line("Dot ball from Yash Gupta.", wide) is False  # missing wide
    assert validate_commentary_line("WICKET! Bowled him, Yash Gupta removes Aarav Sharma!", wicket) is True
    assert validate_commentary_line("Quiet delivery from Yash Gupta.", wicket) is False  # missing wicket
    assert validate_commentary_line("FOUR! Virat Kohli drives it cleanly.", four) is False  # wrong player
    assert validate_commentary_line("FOUR! Aarav Sharma brings up 500 runs!", four) is False  # ungrounded number


async def test_full_match_two_loops_batch_commentary_counts_zero_on_second_loop(app):
    """Measure Gemini batch LLM calls across Loop 1 and Loop 2 (expect 0 on Loop 2)."""
    script = list(DEMO_MATCH_SCRIPT)
    total_balls = len(script)
    batch_size = 20
    expected_batches = math.ceil(total_balls / batch_size)
    gemini_batch_calls = 0

    class CountingGeminiLLM:
        def can_use(self, provider: str, task: str) -> bool:
            return provider == "gemini" and task == "commentary"

        async def generate_commentary_batch(self, balls, timeout_seconds: float = 10.0):
            nonlocal gemini_batch_calls
            gemini_batch_calls += 1
            return {i: template_commentary(b) for i, b in enumerate(balls)}

    llm = CountingGeminiLLM()
    worker = CommentaryWorker(
        session_factory=app.state.session_factory,
        hub=app.state.hub,
        llm_client=llm,
        batch_size=batch_size,
        script=script,
    )

    # Loop 1: prefetch every 20-ball batch ahead of play, then serve every ball.
    loop1_sources = []
    for start in range(0, total_balls, batch_size):
        await worker.prefetch_batch(start)
    for b in script:
        _, src = await worker.generate_for_ball(b)
        loop1_sources.append(src)

    expected_sources = [
        "template"
        if b.get("extraType", b.get("extra_type"))
        in {"wide", "noball", "bye", "legbye"}
        else "llm"
        for b in script
    ]
    loop1_calls = gemini_batch_calls
    assert loop1_calls == expected_batches
    assert loop1_sources == expected_sources

    # Verify DB persistence keyed by content.
    async with app.state.session_factory() as session:
        cached_rows = list((await session.execute(select(CommentaryCache))).scalars().all())
    assert len(cached_rows) == total_balls

    # Simulate a full server restart (clear in-memory cache; DB persists).
    worker._cache.clear()
    gemini_batch_calls = 0

    # Loop 2: exact same seeded match replays; every batch hits DB cache -> ZERO LLM calls!
    loop2_sources = []
    for start in range(0, total_balls, batch_size):
        await worker.prefetch_batch(start)
    for b in script:
        _, src = await worker.generate_for_ball(b)
        loop2_sources.append(src)

    loop2_calls = gemini_batch_calls
    print(
        f"\n[2-Loop Commentary Report] balls={total_balls}, batch_size={batch_size}, "
        f"loop1_llm_calls={loop1_calls}, loop2_llm_calls={loop2_calls}"
    )
    assert loop2_calls == 0
    assert loop2_sources == expected_sources


@pytest.mark.parametrize(
    "bad_line",
    [
        "FOUR! Aarav Sharma is nearing a fifty with that drive!",
        "FOUR! That brings up a half-century for Aarav Sharma!",
        "FOUR! Aarav Sharma reaches his century off Yash Gupta!",
        "FOUR! Thirty runs taken off Yash Gupta now!",
        "FOUR! Aarav Sharma moves to fifty with a boundary!",
        "FOUR! Hat-trick threat from Yash Gupta after that shot!",
        "FOUR! Five-for on the cards for Yash Gupta!",
        "FOUR! Aarav Sharma smashes Yash Gupta for a maiden!",
    ],
)
def test_validate_commentary_rejects_number_words_and_milestones(bad_line):
    four = {
        "innings": 1,
        "over": 1,
        "ball_in_over": 1,
        "striker": "Aarav Sharma",
        "bowler": "Yash Gupta",
        "runs_bat": 4,
        "extra_type": None,
        "extra_runs": 0,
        "wicket_type": None,
    }
    assert validate_commentary_line(bad_line, four) is False


async def test_commentary_queue_full_emits_template_fallback(app):
    worker = CommentaryWorker(
        session_factory=app.state.session_factory,
        hub=app.state.hub,
        max_queue_size=1,
    )
    received: list[dict] = []

    orig_broadcast = app.state.hub.broadcast
    app.state.hub.broadcast = lambda match_id, msg: received.append(msg)
    try:
        b1 = {"seq": 1, "matchId": "demo", "striker": "Aarav Sharma", "bowler": "Yash Gupta", "runsBat": 1, "extraType": None, "extraRuns": 0, "wicketType": None, "over": 1, "ballInOver": 1}
        b2 = {**b1, "seq": 2, "runsBat": 4}
        worker.enqueue(b1)  # fills queue (size 1)
        worker.enqueue(b2)  # queue is FULL -> must emit template commentary immediately!
        await asyncio.sleep(0.05)
    finally:
        app.state.hub.broadcast = orig_broadcast

    assert any(m.get("type") == "commentary" and m.get("ballSeq") == 2 and m.get("source") == "template" for m in received)
