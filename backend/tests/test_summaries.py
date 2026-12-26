import asyncio
import time

import pytest
from sqlalchemy import select

from app.cricket import DEMO_MATCH_ID, TEAM_A, TEAM_B
from app.models import Ball, InningsSummary
from app.summaries import (
    InningsSummaryWorker,
    innings_content_key,
    pick_innings_highlights,
    template_innings_summary,
    validate_summary_text,
)


async def _seed_completed_innings(session, *, cycle: int = 1, start_seq: int = 1) -> int:
    """Seed a short completed innings (10 wickets across 2 overs). Returns last seq."""
    seq = start_seq - 1
    deliveries = [
        # Over 1: 4, 6, 4, W(bowled), W(caught), W(run_out -> not bowler wicket) = 14 runs, 3 wkts
        (1, 1, TEAM_A.players[0], TEAM_A.players[1], TEAM_B.players[6], 4, None, 0, None, None),
        (1, 2, TEAM_A.players[0], TEAM_A.players[1], TEAM_B.players[6], 6, None, 0, None, None),
        (1, 3, TEAM_A.players[0], TEAM_A.players[1], TEAM_B.players[6], 4, None, 0, None, None),
        (1, 4, TEAM_A.players[0], TEAM_A.players[1], TEAM_B.players[6], 0, None, 0, "bowled", TEAM_A.players[0]),
        (1, 5, TEAM_A.players[2], TEAM_A.players[1], TEAM_B.players[6], 0, None, 0, "caught", TEAM_A.players[2]),
        (1, 6, TEAM_A.players[3], TEAM_A.players[1], TEAM_B.players[6], 0, None, 0, "run_out", TEAM_A.players[3]),
        # Over 2: 7 wickets by bowler 7 to finish innings all-out (10 wkts)
        (2, 1, TEAM_A.players[4], TEAM_A.players[1], TEAM_B.players[7], 0, None, 0, "lbw", TEAM_A.players[4]),
        (2, 2, TEAM_A.players[5], TEAM_A.players[1], TEAM_B.players[7], 0, None, 0, "bowled", TEAM_A.players[5]),
        (2, 3, TEAM_A.players[6], TEAM_A.players[1], TEAM_B.players[7], 0, None, 0, "caught", TEAM_A.players[6]),
        (2, 4, TEAM_A.players[7], TEAM_A.players[1], TEAM_B.players[7], 0, None, 0, "caught", TEAM_A.players[7]),
        (2, 5, TEAM_A.players[8], TEAM_A.players[1], TEAM_B.players[7], 0, None, 0, "bowled", TEAM_A.players[8]),
        (2, 6, TEAM_A.players[9], TEAM_A.players[1], TEAM_B.players[7], 0, None, 0, "stumped", TEAM_A.players[9]),
        (3, 1, TEAM_A.players[10], TEAM_A.players[1], TEAM_B.players[6], 1, None, 0, "caught", TEAM_A.players[10]),
    ]
    for ov, bio, s, ns, bw, rb, et, er, wt, po in deliveries:
        seq += 1
        session.add(
            Ball(
                seq=seq,
                match_id=DEMO_MATCH_ID,
                cycle=cycle,
                innings=1,
                over=ov,
                ball_in_over=bio,
                striker=s,
                non_striker=ns,
                bowler=bw,
                runs_bat=rb,
                extra_type=et,
                extra_runs=er,
                wicket_type=wt,
                player_out=po,
                legal=True,
            )
        )
    await session.commit()
    return seq


class StubSummaryLLM:
    def __init__(self, reply=None, *, can_use_flag: bool = True, delay: float = 0.0):
        self.reply = reply
        self.can_use_flag = can_use_flag
        self.delay = delay
        self.calls = 0

    def can_use(self, provider: str, task: str) -> bool:
        return provider == "gemini" and task == "summary" and self.can_use_flag

    async def phrase_innings_summary(self, facts, timeout_seconds: float = 5.0):
        self.calls += 1
        if self.delay:
            await asyncio.sleep(self.delay)
        return self.reply


async def test_pick_highlights_and_validation_rules(app):
    async with app.state.session_factory() as session:
        await _seed_completed_innings(session, cycle=1, start_seq=1)
        balls = list((await session.execute(select(Ball).order_by(Ball.seq.asc()))).scalars().all())

    facts = pick_innings_highlights(DEMO_MATCH_ID, 1, 1, balls)
    assert facts["runs"] == 15
    assert facts["wickets"] == 10
    assert facts["topScorer"]["name"] == TEAM_A.players[0]
    assert facts["topScorer"]["runs"] == 14
    assert facts["bestBowler"]["name"] == TEAM_B.players[7]
    assert facts["bestBowler"]["wickets"] == 6
    assert facts["biggestOver"]["over"] == 1
    assert facts["biggestOver"]["runs"] == 14

    # Grounded phrasing passes.
    headline, highlights = template_innings_summary(facts)
    assert validate_summary_text(headline, highlights, facts) is True

    # Unsupported digit rejected.
    assert validate_summary_text(headline, ["Top scorer hit 500 runs.", highlights[1], highlights[2]], facts) is False
    # Unsupported number word rejected.
    assert validate_summary_text(headline, ["Top scorer hit fifty runs.", highlights[1], highlights[2]], facts) is False
    # Milestone claim rejected.
    assert validate_summary_text(headline, ["Aarav Sharma posted a century.", highlights[1], highlights[2]], facts) is False
    # Unsupported player name rejected.
    assert validate_summary_text(headline, ["Virat Kohli scored 14 runs.", highlights[1], highlights[2]], facts) is False
    # Wrong number of highlights rejected.
    assert validate_summary_text(headline, highlights[:2], facts) is False


async def test_summary_persisted_reused_across_restart_and_identical_cycles(app, client):
    async with app.state.session_factory() as session:
        last_seq_c1 = await _seed_completed_innings(session, cycle=1, start_seq=1)
        balls_c1 = list((await session.execute(select(Ball).where(Ball.cycle == 1).order_by(Ball.seq.asc()))).scalars().all())
        facts = pick_innings_highlights(DEMO_MATCH_ID, 1, 1, balls_c1)
        headline, highlights = template_innings_summary(facts)

    llm = StubSummaryLLM(reply={"headline": headline, "highlights": highlights})
    broadcasts: list[dict] = []
    orig_broadcast = app.state.hub.broadcast
    app.state.hub.broadcast = lambda match_id, msg: broadcasts.append(msg)
    try:
        worker = InningsSummaryWorker(app.state.session_factory, app.state.hub, llm_client=llm)

        # Cycle 1, innings 1 -> calls LLM once and broadcasts without `seq`.
        ev1 = await worker.generate_and_save(DEMO_MATCH_ID, 1, 1, last_seq_c1)
        assert ev1["source"] == "llm"
        assert ev1["type"] == "summary"
        assert "seq" not in ev1
        assert ev1["afterSeq"] == last_seq_c1
        assert len(ev1["highlights"]) == 3
        assert llm.calls == 1

        # Re-running (e.g. after server restart) makes ZERO extra LLM calls.
        ev1_again = await worker.generate_and_save(DEMO_MATCH_ID, 1, 1, last_seq_c1)
        assert ev1_again["headline"] == ev1["headline"]
        assert llm.calls == 1

        # Cycle 2 with identical balls reuses Cycle 1's text with ZERO extra LLM calls!
        async with app.state.session_factory() as session:
            last_seq_c2 = await _seed_completed_innings(session, cycle=2, start_seq=last_seq_c1 + 1)
            balls_c2 = list((await session.execute(select(Ball).where(Ball.cycle == 2).order_by(Ball.seq.asc()))).scalars().all())
        assert innings_content_key(balls_c1) == innings_content_key(balls_c2)

        ev2 = await worker.generate_and_save(DEMO_MATCH_ID, 2, 1, last_seq_c2)
        assert ev2["cycle"] == 2
        assert ev2["headline"] == ev1["headline"]
        assert ev2["source"] == "llm"
        assert "seq" not in ev2
        assert llm.calls == 1  # STILL 1 total!
    finally:
        app.state.hub.broadcast = orig_broadcast

    # Fans who join later can fetch saved summaries via REST.
    res = await client.get("/api/matches/demo/summaries")
    assert res.status_code == 200
    items = res.json()["summaries"]
    assert len(items) == 2
    assert items[0]["cycle"] == 1 and items[1]["cycle"] == 2
    assert all("seq" not in item for item in items)


async def test_summary_fallback_on_bad_llm_output_or_exhausted_cap(app):
    async with app.state.session_factory() as session:
        last_seq = await _seed_completed_innings(session, cycle=1, start_seq=1)

    # Hallucinated name + number -> falls back to template.
    bad_llm = StubSummaryLLM(
        reply={
            "headline": "Innings 1 complete with 999 runs.",
            "highlights": ["Virat scored 999.", "Best bowler took 20.", "Big over."],
        }
    )
    worker = InningsSummaryWorker(app.state.session_factory, app.state.hub, llm_client=bad_llm)
    ev = await worker.generate_and_save(DEMO_MATCH_ID, 1, 1, last_seq)
    assert ev["source"] == "template"
    assert "Virat" not in ev["headline"] and "999" not in ev["headline"]
    assert len(ev["highlights"]) == 3

    # Cap reached -> skips LLM completely and saves template.
    async with app.state.session_factory() as session:
        last_seq_c2 = await _seed_completed_innings(session, cycle=2, start_seq=last_seq + 1)
    # Remove cycle 1 row so cycle 2 doesn't reuse it and tests cap path directly.
    async with app.state.session_factory() as session:
        row = (await session.execute(select(InningsSummary))).scalar_one()
        await session.delete(row)
        await session.commit()

    capped_llm = StubSummaryLLM(can_use_flag=False)
    worker2 = InningsSummaryWorker(app.state.session_factory, app.state.hub, llm_client=capped_llm)
    ev_cap = await worker2.generate_and_save(DEMO_MATCH_ID, 2, 1, last_seq_c2)
    assert ev_cap["source"] == "template"
    assert capped_llm.calls == 0


async def test_summary_generation_never_delays_simulator(app):
    slow_llm = StubSummaryLLM(delay=5.0)
    worker = InningsSummaryWorker(app.state.session_factory, app.state.hub, llm_client=slow_llm)
    app.state.simulator.summary_worker = worker

    # Seed 9 wickets already fallen, then deliver the 10th wicket via simulator.step().
    async with app.state.session_factory() as session:
        for w in range(9):
            session.add(
                Ball(
                    seq=w + 1,
                    match_id=DEMO_MATCH_ID,
                    cycle=1,
                    innings=1,
                    over=1 if w < 6 else 2,
                    ball_in_over=w + 1 if w < 6 else w - 5,
                    striker=TEAM_A.players[w],
                    non_striker=TEAM_A.players[10],
                    bowler=TEAM_B.players[6],
                    runs_bat=0,
                    extra_runs=0,
                    wicket_type="bowled",
                    player_out=TEAM_A.players[w],
                    legal=True,
                )
            )
        await session.commit()
    await app.state.simulator.initialize()

    t0 = time.monotonic()
    ball = await app.state.simulator.step(
        {
            "cycle": 1,
            "innings": 1,
            "over": 2,
            "ball_in_over": 4,
            "striker": TEAM_A.players[9],
            "non_striker": TEAM_A.players[10],
            "bowler": TEAM_B.players[6],
            "runs_bat": 0,
            "extra_type": None,
            "extra_runs": 0,
            "wicket_type": "bowled",
            "player_out": TEAM_A.players[9],
            "legal": True,
        }
    )
    elapsed = time.monotonic() - t0
    assert ball["seq"] == 10
    assert elapsed < 0.5  # Simulator returned immediately without waiting on summary LLM.
