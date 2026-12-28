"""Always-live T20 ball simulator driving match `demo` (SPEC sections 3 and 6)."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import random
import time
import zlib
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import delete, func, select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.cricket import (
    DEMO_MATCH_ID,
    MAX_LEGAL_BALLS,
    MAX_WICKETS,
    TEAMS_BY_MATCH,
    Team,
    ball_label,
    compute_scorecard,
    runs_that_rotate_strike,
)
from app.cycle_cache import CurrentCycleCache
from app.demo_match import DEMO_MATCH_SCRIPT, delivery_content_key, pick_bowler, script_hash
from app.models import Ball
from app.ws_hub import WebSocketHub

logger = logging.getLogger(__name__)

RETAINED_CYCLES = 12

# Realistic T20 outcome weights.
_OUTCOMES: list[tuple[str, float]] = [
    ("0", 0.30),
    ("1", 0.32),
    ("2", 0.08),
    ("3", 0.01),
    ("4", 0.11),
    ("6", 0.05),
    ("wide", 0.03),
    ("noball", 0.015),
    ("bye", 0.015),
    ("legbye", 0.02),
    ("wicket", 0.05),
]
_OUTCOME_LABELS = [name for name, _ in _OUTCOMES]
_OUTCOME_WEIGHTS = [weight for _, weight in _OUTCOMES]
_WICKET_TYPES = ["caught", "bowled", "lbw", "run_out", "stumped"]
_WICKET_WEIGHTS = [0.45, 0.25, 0.12, 0.12, 0.06]


@dataclass
class NextBallState:
    cycle: int
    innings: int
    over: int
    legal_balls_in_over: int
    striker: str
    non_striker: str
    bowler: str
    next_batter_idx: int
    last_bowler: str | None


def serialize_ball(ball: Ball, sent_at_ms: int | None = None) -> dict[str, Any]:
    created_at = ball.created_at.isoformat() if ball.created_at is not None else None
    payload: dict[str, Any] = {
        "type": "ball",
        "seq": int(ball.seq),
        "matchId": ball.match_id,
        "cycle": ball.cycle,
        "innings": ball.innings,
        "over": ball.over,
        "ballInOver": ball.ball_in_over,
        "striker": ball.striker,
        "nonStriker": ball.non_striker,
        "bowler": ball.bowler,
        "runsBat": ball.runs_bat,
        "extraType": ball.extra_type,
        "extraRuns": ball.extra_runs,
        "wicketType": ball.wicket_type,
        "playerOut": ball.player_out,
        "legal": bool(ball.legal),
        "label": ball_label(ball),
        "createdAt": created_at,
    }
    if sent_at_ms is not None:
        payload["sentAt"] = sent_at_ms
    return payload


def _pick_bowler(bowling_team: Team, last_bowler: str | None, over_num: int) -> str:
    # Rotate among the last 5 players (bowlers), never bowling consecutive overs.
    pool = list(bowling_team.players[6:])
    candidates = [p for p in pool if p != last_bowler] or pool
    return candidates[(over_num - 1) % len(candidates)]


def _fresh_innings_state(
    cycle: int,
    innings: int,
    batting_team: Team,
    bowling_team: Team,
) -> NextBallState:
    return NextBallState(
        cycle=cycle,
        innings=innings,
        over=1,
        legal_balls_in_over=0,
        striker=batting_team.players[0],
        non_striker=batting_team.players[1],
        bowler=_pick_bowler(bowling_team, None, 1),
        next_batter_idx=2,
        last_bowler=None,
    )


def derive_next_state(cycle_balls: list[Ball], current_cycle: int, match_id: str) -> NextBallState:
    """Reconstruct exact next-delivery state strictly from persisted balls of `current_cycle`."""
    team_a, team_b = TEAMS_BY_MATCH[match_id]
    if not cycle_balls:
        return _fresh_innings_state(current_cycle, 1, team_a, team_b)

    inn1_balls = [b for b in cycle_balls if b.innings == 1]
    inn2_balls = [b for b in cycle_balls if b.innings == 2]

    inn1_runs = sum(b.runs_bat + b.extra_runs for b in inn1_balls)
    inn1_wickets = sum(1 for b in inn1_balls if b.wicket_type is not None)
    inn1_legal = sum(1 for b in inn1_balls if b.legal)
    inn1_done = inn1_wickets >= MAX_WICKETS or inn1_legal >= MAX_LEGAL_BALLS

    if inn1_done and not inn2_balls:
        return _fresh_innings_state(current_cycle, 2, team_b, team_a)

    if inn1_done:
        target = inn1_runs + 1
        inn2_runs = sum(b.runs_bat + b.extra_runs for b in inn2_balls)
        inn2_wickets = sum(1 for b in inn2_balls if b.wicket_type is not None)
        inn2_legal = sum(1 for b in inn2_balls if b.legal)
        inn2_done = (
            inn2_wickets >= MAX_WICKETS
            or inn2_legal >= MAX_LEGAL_BALLS
            or inn2_runs >= target
        )
        if inn2_done:
            return _fresh_innings_state(current_cycle + 1, 1, team_a, team_b)
        active_innings = 2
        active_balls = inn2_balls
        batting_team, bowling_team = team_b, team_a
    else:
        active_innings = 1
        active_balls = inn1_balls
        batting_team, bowling_team = team_a, team_b

    # Replay active innings balls deterministically to get exact striker, non-striker, bowler.
    state = _fresh_innings_state(current_cycle, active_innings, batting_team, bowling_team)
    for b in active_balls:
        striker = b.striker
        non_striker = b.non_striker
        bowler = b.bowler

        # Bring in next batter immediately if someone got out.
        if b.wicket_type is not None and state.next_batter_idx < len(batting_team.players):
            incoming = batting_team.players[state.next_batter_idx]
            state.next_batter_idx += 1
            out_player = b.player_out or striker
            if out_player == non_striker:
                non_striker = incoming
            else:
                striker = incoming

        # Rotate strike on odd physical runs.
        if runs_that_rotate_strike(b) % 2 == 1:
            striker, non_striker = non_striker, striker

        if b.legal:
            state.legal_balls_in_over += 1
            if state.legal_balls_in_over >= 6:
                state.over += 1
                state.legal_balls_in_over = 0
                striker, non_striker = non_striker, striker
                state.last_bowler = bowler
                bowler = _pick_bowler(bowling_team, bowler, state.over)
        state.striker = striker
        state.non_striker = non_striker
        state.bowler = bowler

    return state


def generate_delivery(state: NextBallState, rng: random.Random) -> dict[str, Any]:
    outcome = rng.choices(_OUTCOME_LABELS, weights=_OUTCOME_WEIGHTS, k=1)[0]
    runs_bat = 0
    extra_type: str | None = None
    extra_runs = 0
    wicket_type: str | None = None
    player_out: str | None = None
    legal = True

    if outcome in {"0", "1", "2", "3", "4", "6"}:
        runs_bat = int(outcome)
    elif outcome == "wide":
        extra_type = "wide"
        extra_runs = 1 if rng.random() < 0.85 else 2
        legal = False
    elif outcome == "noball":
        extra_type = "noball"
        extra_runs = 1
        runs_bat = rng.choices([0, 1, 2, 4, 6], weights=[0.45, 0.25, 0.1, 0.15, 0.05], k=1)[0]
        legal = False
    elif outcome == "bye":
        extra_type = "bye"
        extra_runs = rng.choices([1, 2, 4], weights=[0.75, 0.15, 0.1], k=1)[0]
    elif outcome == "legbye":
        extra_type = "legbye"
        extra_runs = rng.choices([1, 2, 4], weights=[0.75, 0.15, 0.1], k=1)[0]
    elif outcome == "wicket":
        wicket_type = rng.choices(_WICKET_TYPES, weights=_WICKET_WEIGHTS, k=1)[0]
        if wicket_type == "run_out" and rng.random() < 0.4:
            player_out = state.non_striker
        else:
            player_out = state.striker

    return {
        "cycle": state.cycle,
        "innings": state.innings,
        "over": state.over,
        "ball_in_over": state.legal_balls_in_over + 1,
        "striker": state.striker,
        "non_striker": state.non_striker,
        "bowler": state.bowler,
        "runs_bat": runs_bat,
        "extra_type": extra_type,
        "extra_runs": extra_runs,
        "wicket_type": wicket_type,
        "player_out": player_out,
        "legal": legal,
    }


class MatchSimulator:
    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        hub: WebSocketHub,
        match_id: str = DEMO_MATCH_ID,
        interval_seconds: float = 2.0,
        seed: int | None = None,
        commentary_worker: Any = None,
        summary_worker: Any = None,
        script: tuple[dict[str, Any], ...] | list[dict[str, Any]] | None = None,
        cycle_cache: CurrentCycleCache | None = None,
    ) -> None:
        self.session_factory = session_factory
        self.hub = hub
        self.match_id = match_id
        self.interval_seconds = interval_seconds
        self.commentary_worker = commentary_worker
        self.summary_worker = summary_worker
        self.script = list(script) if script is not None else list(DEMO_MATCH_SCRIPT)
        self.script_hash = script_hash(self.script) if self.script else ""
        self.cycle_cache = cycle_cache if cycle_cache is not None else CurrentCycleCache()
        self._rng = random.Random(seed)
        self._lock = asyncio.Lock()
        self._task: asyncio.Task[None] | None = None
        self._stop_event = asyncio.Event()
        self._last_seq: int = 0
        self._initialized = False
        self._last_error_key: str | None = None
        self._error_count: int = 0
        self._pg_lock_key: int = zlib.crc32(f"krikbuzz-sim:{match_id}".encode("utf-8"))

    def _reset_cached_state(self) -> None:
        """Discard all cached simulator state so the next tick rebuilds from DB."""
        self._last_seq = 0
        self.cycle_cache.invalidate(self.match_id)
        self._initialized = False

    @property
    def lock(self) -> asyncio.Lock:
        """Match delivery lock shared with predictions so lock checks are atomic."""
        return self._lock

    @property
    def pg_lock_key(self) -> int:
        """Advisory lock key shared with predictions on PostgreSQL."""
        return self._pg_lock_key

    @property
    def last_seq(self) -> int:
        """Last persisted delivery sequence number."""
        return self._last_seq

    async def initialize(self) -> None:
        """Resume sequence counter from max(seq) so seq never resets across restarts."""
        async with self._lock:
            async with self.session_factory() as session:
                max_seq = await session.scalar(select(func.max(Ball.seq)))
                self._last_seq = int(max_seq or 0)
            self._initialized = True
            logger.info("Simulator initialized for %s at last_seq=%d", self.match_id, self._last_seq)

    def start(self) -> None:
        if self._task is None or self._task.done():
            self._stop_event.clear()
            self._task = asyncio.create_task(self._run_loop())

    async def stop(self) -> None:
        self._stop_event.set()
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
            self._task = None

    async def _run_loop(self) -> None:
        try:
            next_deadline = time.monotonic()
            while not self._stop_event.is_set():
                next_deadline += self.interval_seconds
                try:
                    await self.step()
                    if self._last_error_key is not None:
                        logger.info(
                            "Simulator recovered for %s after %d failed tick(s)",
                            self.match_id,
                            self._error_count,
                        )
                        self._last_error_key = None
                        self._error_count = 0
                except Exception as exc:
                    self._reset_cached_state()
                    detail = str(exc).splitlines()[0][:180] if str(exc) else ""
                    error_key = f"{type(exc).__name__}: {detail}".strip(": ")
                    self._error_count += 1
                    if error_key != self._last_error_key:
                        self._last_error_key = error_key
                        logger.error(
                            "Simulator tick failed for %s: %s",
                            self.match_id,
                            error_key,
                        )
                now = time.monotonic()
                if next_deadline < now:
                    # Avoid firing a tight burst if we ever fall behind a full interval.
                    next_deadline = now
                delay = next_deadline - now
                if delay > 0:
                    with contextlib.suppress(TimeoutError):
                        await asyncio.wait_for(self._stop_event.wait(), timeout=delay)
        except asyncio.CancelledError:
            pass

    async def step(self, delivery_override: dict[str, Any] | None = None) -> dict[str, Any]:
        """Persist one delivery, prune old cycles, and broadcast it live to the WS hub.

        On PostgreSQL, holds a transaction-scoped advisory lock so overlapping deploy
        instances serialize writes without duplicating or skipping deliveries.
        On any error, rolls back and resets cached state so the next tick rebuilds from DB.
        """
        if not self._initialized:
            await self.initialize()

        async with self._lock:
            async with self.session_factory() as session:
                try:
                    # Serialize overlapping Render instances during rolling deploys (Postgres only).
                    bind = session.get_bind()
                    if bind is not None and bind.dialect.name == "postgresql":
                        await session.execute(
                            text("SELECT pg_advisory_xact_lock(:lock_key)"),
                            {"lock_key": self._pg_lock_key},
                        )

                    # Keep the cheap max(seq) check every tick; reload full cycle balls only when
                    # cache is empty or db_max_seq differs (restart, rollback, or another instance).
                    db_max_seq = int((await session.scalar(select(func.max(Ball.seq)))) or 0)
                    self._last_seq = db_max_seq

                    cached = self.cycle_cache.get_if_fresh(self.match_id, db_max_seq)
                    if cached is not None:
                        current_cycle, cycle_balls = cached
                    else:
                        latest_cycle = await session.scalar(
                            select(func.max(Ball.cycle)).where(Ball.match_id == self.match_id)
                        )
                        current_cycle = int(latest_cycle or 1)
                        result = await session.execute(
                            select(Ball)
                            .where(Ball.match_id == self.match_id, Ball.cycle == current_cycle)
                            .order_by(Ball.seq.asc())
                        )
                        cycle_balls = list(result.scalars().all())
                    state = derive_next_state(cycle_balls, current_cycle, self.match_id)

                    if delivery_override is not None:
                        delivery = delivery_override
                        ball_index = len(cycle_balls)
                    elif self.script:
                        # Check persisted prefix against the current script so a mid-innings
                        # deploy never mixes old and new scripts; roll to a new cycle if it differs.
                        prefix_matches = len(cycle_balls) <= len(self.script) and all(
                            delivery_content_key(existing) == delivery_content_key(self.script[i])
                            for i, existing in enumerate(cycle_balls)
                        )
                        if (
                            state.cycle > current_cycle
                            or len(cycle_balls) >= len(self.script)
                            or not prefix_matches
                        ):
                            target_cycle = current_cycle + 1
                            ball_index = 0
                        else:
                            target_cycle = current_cycle
                            ball_index = len(cycle_balls)
                        delivery = {"cycle": target_cycle, **self.script[ball_index]}
                    else:
                        delivery = generate_delivery(state, self._rng)
                        ball_index = len(cycle_balls)

                    next_seq = self._last_seq + 1
                    created_at = datetime.now(timezone.utc)
                    ball = Ball(
                        seq=next_seq,
                        match_id=self.match_id,
                        created_at=created_at,
                        **delivery,
                    )
                    session.add(ball)

                    # Keep only the last 12 cycles so storage stays bounded (SPEC section 3).
                    if delivery["cycle"] > RETAINED_CYCLES:
                        cutoff_cycle = delivery["cycle"] - RETAINED_CYCLES
                        await session.execute(
                            delete(Ball).where(
                                Ball.match_id == self.match_id,
                                Ball.cycle <= cutoff_cycle,
                            )
                        )

                    all_cycle_balls = (
                        [ball]
                        if delivery["cycle"] > current_cycle
                        else [*cycle_balls, ball]
                    )

                    await session.flush()
                    # Score any newly completed over inside the same transaction (idempotent),
                    # reusing the in-memory cycle ball list instead of re-querying `balls`.
                    from app.predictions import score_completed_overs

                    await score_completed_overs(
                        session,
                        self.match_id,
                        delivery["cycle"],
                        cycle_balls=all_cycle_balls,
                    )

                    await session.commit()
                    # Update shared cache ONLY after commit succeeds.
                    self._last_seq = next_seq
                    self.cycle_cache.store(
                        self.match_id, delivery["cycle"], next_seq, all_cycle_balls
                    )
                    self._initialized = True
                except Exception:
                    with contextlib.suppress(Exception):
                        await session.rollback()
                    self._reset_cached_state()
                    raise

            # Detect whether this delivery just completed its innings.
            post_state = derive_next_state(all_cycle_balls, delivery["cycle"], self.match_id)
            innings_ended = (
                post_state.innings != delivery["innings"]
                or post_state.cycle != delivery["cycle"]
            )

            sent_at_ms = int(time.time() * 1000)
            payload = serialize_ball(ball, sent_at_ms=sent_at_ms)
            # Broadcast inside the lock (non-blocking) so seq order never swaps across concurrent calls.
            self.hub.broadcast(self.match_id, payload)
        # Never await commentary or summary generation in the simulator (SPEC section 7).
        if self.commentary_worker is not None:
            self.commentary_worker.enqueue(payload)
            if hasattr(self.commentary_worker, "request_prefetch"):
                # Prefetch ahead of play in batches of 20 without blocking live balls.
                self.commentary_worker.request_prefetch(ball_index + 1)
        if innings_ended and self.summary_worker is not None:
            self.summary_worker.enqueue(
                self.match_id, delivery["cycle"], delivery["innings"], next_seq
            )
        return payload


async def get_match_balls_window(
    session_factory: async_sessionmaker[AsyncSession],
    match_id: str,
    since: int,
) -> tuple[list[dict[str, Any]], int | None, bool]:
    """Return (balls_after_since, min_retained_seq, truncated).

    `truncated` is True when `since` is older than the retained 12-cycle history.
    """
    effective_since = max(0, since)
    async with session_factory() as session:
        min_seq_raw = await session.scalar(
            select(func.min(Ball.seq)).where(Ball.match_id == match_id)
        )
        min_seq = int(min_seq_raw) if min_seq_raw is not None else None
        result = await session.execute(
            select(Ball)
            .where(Ball.match_id == match_id, Ball.seq > effective_since)
            .order_by(Ball.seq.asc())
        )
        balls = result.scalars().all()
    truncated = effective_since > 0 and min_seq is not None and effective_since < min_seq - 1
    return [serialize_ball(b) for b in balls], min_seq, truncated


async def get_match_balls_since(
    session_factory: async_sessionmaker[AsyncSession],
    match_id: str,
    since: int,
) -> list[dict[str, Any]]:
    balls, _, _ = await get_match_balls_window(session_factory, match_id, since)
    return balls


async def get_match_summary(
    session_factory: async_sessionmaker[AsyncSession],
    match_id: str,
    cycle_cache: CurrentCycleCache | None = None,
) -> dict[str, Any]:
    team_a, team_b = TEAMS_BY_MATCH[match_id]
    if cycle_cache is not None:
        current_cycle, cycle_balls = await cycle_cache.load(
            match_id, session_factory=session_factory
        )
    else:
        async with session_factory() as session:
            latest_cycle = await session.scalar(
                select(func.max(Ball.cycle)).where(Ball.match_id == match_id)
            )
            current_cycle = int(latest_cycle or 1)
            result = await session.execute(
                select(Ball)
                .where(Ball.match_id == match_id, Ball.cycle == current_cycle)
                .order_by(Ball.seq.asc())
            )
            cycle_balls = list(result.scalars().all())

    scorecard = compute_scorecard(cycle_balls, match_id=match_id, cycle=current_cycle)
    return {
        "id": match_id,
        "title": f"{team_a.name} vs {team_b.name}",
        "teams": [
            {"code": team_a.code, "name": team_a.name},
            {"code": team_b.code, "name": team_b.name},
        ],
        "format": "T20",
        "status": scorecard["status"],
        "cycle": scorecard["cycle"],
        "lastSeq": scorecard["lastSeq"],
        "scorecard": scorecard,
    }
