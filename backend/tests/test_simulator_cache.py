"""Tests for shared CurrentCycleCache across simulator, matches, leaderboard, and predictions."""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import event, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.cricket import DEMO_MATCH_ID, TEAM_A, TEAM_B
from app.cycle_cache import CurrentCycleCache
from app.db import Base, make_engine, make_session_factory
from app.demo_match import DEMO_MATCH_SCRIPT
from app.main import create_app
from app.models import Ball, Prediction, User
from app.predictions import load_current_cycle_balls, runs_to_bucket
from app.simulator import MatchSimulator, get_match_summary
from app.ws_hub import WebSocketHub


def _attach_ball_select_counter(engine) -> list[str]:
    """Record every full-row SELECT against `balls` (excluding max()/count() aggregates)."""
    full_selects: list[str] = []

    @event.listens_for(engine.sync_engine, "before_cursor_execute")
    def _on_query(conn, cursor, statement, parameters, context, executemany):
        normalized = " ".join(statement.lower().split())
        if (
            normalized.startswith("select ")
            and " from balls" in normalized
            and "max(balls." not in normalized
            and "count(" not in normalized
        ):
            full_selects.append(normalized)

    return full_selects


async def _setup_sim(tmp_path: Path, name: str = "sim_cache.db", script=None):
    engine = make_engine(f"sqlite+aiosqlite:///{(tmp_path / name).as_posix()}")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    session_factory = make_session_factory(engine)
    cache = CurrentCycleCache()
    hub = WebSocketHub()
    sim = MatchSimulator(
        session_factory=session_factory,
        hub=hub,
        match_id=DEMO_MATCH_ID,
        script=script,
        cycle_cache=cache,
    )
    await sim.initialize()
    return engine, session_factory, sim, cache


def _make_app_settings(tmp_path: Path, db_name: str = "shared_cache.db") -> Settings:
    dist_dir = tmp_path / "dist"
    dist_dir.mkdir(exist_ok=True)
    (dist_dir / "index.html").write_text(
        '<html><head><meta name="csp-nonce" content="" /></head><body>ok</body></html>',
        encoding="utf-8",
    )
    return Settings(
        env="test",
        database_url=f"sqlite+aiosqlite:///{(tmp_path / db_name).as_posix()}",
        jwt_secret="cache-test-jwt-secret-key-at-least-32-bytes",
        jwt_expire_minutes=60,
        admin_email="",
        admin_password="",
        admin_name="Admin",
        frontend_dist_dir=dist_dir,
        enable_simulator=False,
    )


async def test_simulator_cache_skips_full_cycle_selects_and_scores_overs(tmp_path: Path):
    engine, session_factory, sim, cache = await _setup_sim(tmp_path)
    full_selects = _attach_ball_select_counter(engine)

    async with session_factory() as session:
        user = User(email="cache@example.com", pw_hash="hash", name="Cache Fan", role="fan")
        session.add(user)
        await session.flush()
        session.add(
            Prediction(
                user_id=user.id,
                match_id=DEMO_MATCH_ID,
                cycle=1,
                innings=1,
                over=1,
                bucket="6-10",
                points=None,
            )
        )
        await session.commit()

    # Tick 1 (cold cache) loads once (and does NOT re-load inside score_completed_overs).
    first = await sim.step()
    assert len(full_selects) == 1
    assert first["seq"] == 1

    # Ticks 2-10 (warm cache) run 0 full-row SELECTs from `balls`.
    full_selects.clear()
    total_over1_runs = int(first["runsBat"]) + int(first["extraRuns"])
    for _ in range(9):
        ball = await sim.step()
        if ball["over"] == 1:
            total_over1_runs += int(ball["runsBat"]) + int(ball["extraRuns"])
    assert full_selects == []
    entry = cache.get_entry(DEMO_MATCH_ID)
    assert entry is not None and entry.max_seq == 10

    # Summary & leaderboard loaders reuse the exact same cache with 0 full-row SELECTs.
    summary = await get_match_summary(session_factory, DEMO_MATCH_ID, cycle_cache=cache)
    async with session_factory() as session:
        lb_cycle, lb_balls = await load_current_cycle_balls(
            session, DEMO_MATCH_ID, cycle_cache=cache
        )
    assert summary["lastSeq"] == 10
    assert lb_cycle == 1 and len(lb_balls) == 10
    assert full_selects == []

    async with session_factory() as session:
        pred = (await session.execute(select(Prediction))).scalar_one()
    expected_bucket = runs_to_bucket(total_over1_runs)
    if expected_bucket == "6-10":
        assert pred.points == 10
    elif expected_bucket in {"0-5", "11+"}:
        assert pred.points == 3
    else:
        assert pred.points == 0

    await engine.dispose()


async def test_simulator_cache_reloads_on_external_write_overlap(tmp_path: Path):
    engine, session_factory, sim, cache = await _setup_sim(tmp_path, name="overlap.db")
    full_selects = _attach_ball_select_counter(engine)

    await sim.step()
    await sim.step()
    full_selects.clear()

    # Simulate an overlapping deploy instance writing seq=3 (same active script) directly to DB.
    async with session_factory() as session:
        session.add(
            Ball(
                seq=3,
                match_id=DEMO_MATCH_ID,
                cycle=1,
                created_at=datetime.now(timezone.utc),
                **DEMO_MATCH_SCRIPT[2],
            )
        )
        await session.commit()

    # Reader endpoints must NOT serve stale seq=2 after an external write at seq=3.
    summary = await get_match_summary(session_factory, DEMO_MATCH_ID, cycle_cache=cache)
    assert summary["lastSeq"] == 3
    assert len(full_selects) == 1

    # Simulator now hits the refreshed cache at seq=3 with 0 extra full-row SELECTs.
    full_selects.clear()
    ball4 = await sim.step()
    assert ball4["cycle"] == 1
    assert ball4["seq"] == 4
    assert full_selects == []
    entry = cache.get_entry(DEMO_MATCH_ID)
    assert entry is not None and entry.max_seq == 4 and len(entry.balls) == 4

    await engine.dispose()


async def test_simulator_cache_resets_on_commit_failure_and_recovers(tmp_path: Path, monkeypatch):
    engine, _, sim, cache = await _setup_sim(tmp_path, name="rollback.db")
    full_selects = _attach_ball_select_counter(engine)

    await sim.step()
    entry = cache.get_entry(DEMO_MATCH_ID)
    assert entry is not None and entry.max_seq == 1
    full_selects.clear()

    original_commit = AsyncSession.commit
    fail_once = {"triggered": True}

    async def flaky_commit(self):
        if fail_once["triggered"]:
            fail_once["triggered"] = False
            raise RuntimeError("simulated DB commit failure")
        return await original_commit(self)

    monkeypatch.setattr(AsyncSession, "commit", flaky_commit)
    with pytest.raises(RuntimeError, match="simulated DB commit failure"):
        await sim.step()

    assert cache.get_entry(DEMO_MATCH_ID) is None

    # Recovery tick reloads from DB and continues cleanly from seq=2 (not 3).
    recovered = await sim.step()
    assert recovered["seq"] == 2
    assert len(full_selects) == 1
    entry = cache.get_entry(DEMO_MATCH_ID)
    assert entry is not None and entry.max_seq == 2
    assert [int(b.seq) for b in entry.balls] == [1, 2]

    await engine.dispose()


async def test_simulator_cache_rolls_over_cleanly_on_new_cycle(tmp_path: Path):
    tiny_script = [
        {
            "innings": 1,
            "over": 1,
            "ball_in_over": 1,
            "striker": TEAM_A.players[0],
            "non_striker": TEAM_A.players[1],
            "bowler": TEAM_B.players[6],
            "runs_bat": 1,
            "extra_type": None,
            "extra_runs": 0,
            "wicket_type": None,
            "player_out": None,
            "legal": True,
        },
        {
            "innings": 1,
            "over": 1,
            "ball_in_over": 2,
            "striker": TEAM_A.players[1],
            "non_striker": TEAM_A.players[0],
            "bowler": TEAM_B.players[6],
            "runs_bat": 4,
            "extra_type": None,
            "extra_runs": 0,
            "wicket_type": None,
            "player_out": None,
            "legal": True,
        },
    ]
    engine, session_factory, sim, cache = await _setup_sim(
        tmp_path, name="cycle_roll.db", script=tiny_script
    )
    full_selects = _attach_ball_select_counter(engine)

    b1 = await sim.step()
    b2 = await sim.step()
    assert (b1["cycle"], b1["seq"]) == (1, 1)
    assert (b2["cycle"], b2["seq"]) == (1, 2)
    full_selects.clear()

    # Next tick rolls to cycle 2 using the cache (0 full-row SELECTs) and resets cache to [b3].
    b3 = await sim.step()
    assert (b3["cycle"], b3["seq"]) == (2, 3)
    assert full_selects == []
    entry = cache.get_entry(DEMO_MATCH_ID)
    assert entry is not None and entry.cycle == 2 and entry.max_seq == 3
    assert [int(b.seq) for b in entry.balls] == [3]

    # Shared readers immediately see cycle 2 / seq 3 with 0 extra full-row SELECTs.
    summary = await get_match_summary(session_factory, DEMO_MATCH_ID, cycle_cache=cache)
    async with session_factory() as session:
        lb_cycle, lb_balls = await load_current_cycle_balls(
            session, DEMO_MATCH_ID, cycle_cache=cache
        )
    assert summary["cycle"] == 2 and summary["lastSeq"] == 3
    assert lb_cycle == 2 and [int(b.seq) for b in lb_balls] == [3]
    assert full_selects == []

    await engine.dispose()


async def test_fifty_concurrent_requests_after_new_ball_trigger_one_reload(tmp_path: Path):
    app = create_app(_make_app_settings(tmp_path))
    async with app.router.lifespan_context(app):
        full_selects = _attach_ball_select_counter(app.state.engine)
        await app.state.simulator.step()
        await app.state.simulator.step()

        # Simulate a new ball committed externally (so cache is stale at seq=2 while DB is seq=3).
        async with app.state.session_factory() as session:
            session.add(
                Ball(
                    seq=3,
                    match_id=DEMO_MATCH_ID,
                    cycle=1,
                    created_at=datetime.now(timezone.utc),
                    **DEMO_MATCH_SCRIPT[2],
                )
            )
            await session.commit()

        full_selects.clear()
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            tasks = [
                client.get("/api/matches")
                if i % 2 == 0
                else client.get("/api/matches/demo/leaderboard")
                for i in range(50)
            ]
            responses = await asyncio.gather(*tasks)

        assert all(r.status_code == 200 for r in responses)
        for i, res in enumerate(responses):
            if i % 2 == 0:
                assert res.json()["matches"][0]["lastSeq"] == 3
            else:
                assert res.json()["openWindow"] == {"cycle": 1, "innings": 1, "over": 2}

        # All 50 concurrent requests must have caused EXACTLY ONE full-cycle DB reload.
        assert len(full_selects) == 1


async def test_shared_cache_serves_fresh_data_after_external_write_and_cycle_rollover(
    tmp_path: Path,
):
    app = create_app(_make_app_settings(tmp_path, db_name="api_rollover.db"))
    async with app.router.lifespan_context(app):
        full_selects = _attach_ball_select_counter(app.state.engine)
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            await app.state.simulator.step()
            full_selects.clear()

            # Warm shared cache via API (0 full-row SELECTs because simulator populated it).
            res1 = await client.get("/api/matches")
            lb1 = await client.get("/api/matches/demo/leaderboard")
            assert res1.json()["matches"][0]["lastSeq"] == 1
            assert lb1.json()["openWindow"] == {"cycle": 1, "innings": 1, "over": 2}
            assert full_selects == []

            # External write bumps into cycle 2 (seq=2). Both endpoints must see cycle 2 immediately.
            async with app.state.session_factory() as session:
                session.add(
                    Ball(
                        seq=2,
                        match_id=DEMO_MATCH_ID,
                        cycle=2,
                        created_at=datetime.now(timezone.utc),
                        **DEMO_MATCH_SCRIPT[0],
                    )
                )
                await session.commit()

            res2 = await client.get("/api/matches")
            lb2 = await client.get("/api/matches/demo/leaderboard")
            assert res2.json()["matches"][0]["cycle"] == 2
            assert res2.json()["matches"][0]["lastSeq"] == 2
            assert lb2.json()["openWindow"] == {"cycle": 2, "innings": 1, "over": 2}
            # Only one reload served both /api/matches and /leaderboard.
            assert len(full_selects) == 1
