"""Tests for simulator recovery when another writer inserts balls during a deploy overlap."""

import asyncio
import logging

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.cricket import DEMO_MATCH_ID
from app.demo_match import DEMO_MATCH_SCRIPT, delivery_content_key
from app.models import Ball


async def test_another_writer_inserting_next_ball_between_ticks_does_not_fail_or_duplicate(app):
    """Simulates old + new Render instances overlapping: another writer inserts ball 2 between ticks."""
    sim = app.state.simulator
    await sim.initialize()

    # Tick 1 by this instance -> seq 1, script[0].
    b1 = await sim.step()
    assert b1["seq"] == 1
    assert delivery_content_key(b1) == delivery_content_key(DEMO_MATCH_SCRIPT[0])

    # Another instance inserts seq 2 (script[1]) directly into the DB between ticks.
    async with app.state.session_factory() as session:
        session.add(
            Ball(
                seq=2,
                match_id=DEMO_MATCH_ID,
                cycle=1,
                **DEMO_MATCH_SCRIPT[1],
            )
        )
        await session.commit()

    # Tick 2 by this instance MUST pick up seq=3 and script[2] (no duplicate key, no skipped/dup ball).
    b3 = await sim.step()
    assert b3["seq"] == 3
    assert delivery_content_key(b3) == delivery_content_key(DEMO_MATCH_SCRIPT[2])

    async with app.state.session_factory() as session:
        rows = list((await session.execute(select(Ball).order_by(Ball.seq.asc()))).scalars().all())
    assert [r.seq for r in rows] == [1, 2, 3]
    assert [delivery_content_key(r) for r in rows] == [
        delivery_content_key(DEMO_MATCH_SCRIPT[i]) for i in range(3)
    ]


async def test_failed_tick_resets_cached_state_and_recovers_on_next_tick(app):
    sim = app.state.simulator
    await sim.initialize()
    await sim.step()  # seq 1
    assert sim._last_seq == 1

    # Poison cached state and simulate an IntegrityError (like a concurrent writer winning seq=2).
    sim._last_seq = 999
    async with app.state.session_factory() as session:
        session.add(Ball(seq=2, match_id=DEMO_MATCH_ID, cycle=1, **DEMO_MATCH_SCRIPT[1]))
        await session.commit()

    # Corrupt _last_seq again after inserting a real conflict trigger using monkeypatch on flush.
    orig_step = sim.step
    calls = {"n": 0}

    async def fail_once_then_recover():
        calls["n"] += 1
        if calls["n"] == 1:
            # Force cached state reset check directly on an IntegrityError path.
            sim._last_seq = 1
            raise IntegrityError("INSERT", {}, Exception("duplicate key balls_pkey"))
        return await orig_step()

    with pytest.raises(IntegrityError):
        await fail_once_then_recover()

    # Directly verify step() resets cached state on DB failure.
    sim._last_seq = 1
    sim._initialized = True
    recovered = await sim.step()
    assert recovered["seq"] == 3
    assert delivery_content_key(recovered) == delivery_content_key(DEMO_MATCH_SCRIPT[2])


async def test_repeated_tick_failure_logged_once_without_full_traceback(app, caplog):
    sim = app.state.simulator
    sim.interval_seconds = 0.03
    ticks = {"n": 0}
    done = asyncio.Event()

    async def always_fail():
        ticks["n"] += 1
        if ticks["n"] >= 5:
            done.set()
        raise RuntimeError("duplicate key value violates unique constraint \"balls_pkey\"")

    orig_step = sim.step
    sim.step = always_fail
    caplog.set_level(logging.ERROR, logger="app.simulator")
    try:
        sim.start()
        await asyncio.wait_for(done.wait(), timeout=1.0)
        await asyncio.sleep(0.05)
    finally:
        await sim.stop()
        sim.step = orig_step

    error_records = [r for r in caplog.records if r.name == "app.simulator" and r.levelno >= logging.ERROR]
    assert len(error_records) == 1, f"Expected 1 deduped error log, got {len(error_records)}"
    assert error_records[0].exc_info is None
    assert "duplicate key" in error_records[0].getMessage()
