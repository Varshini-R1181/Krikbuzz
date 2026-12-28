"""Shared in-memory cache of the current cycle's balls (single-flight reload).

- Validated on every read by a cheap `SELECT max(seq) FROM balls` check so cached
  data older than `max(seq)` is never served.
- Simultaneous requests after a new ball share a per-match asyncio.Lock so only
  ONE full-cycle reload hits the database.
- The simulator updates this cache only after a successful commit and invalidates
  it on rollback/error.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models import Ball


@dataclass(frozen=True)
class _CycleCacheEntry:
    cycle: int
    max_seq: int
    balls: tuple[Ball, ...]


class CurrentCycleCache:
    def __init__(self) -> None:
        self._entries: dict[str, _CycleCacheEntry] = {}
        self._locks: dict[str, asyncio.Lock] = {}

    def get_if_fresh(
        self, match_id: str, db_max_seq: int
    ) -> tuple[int, list[Ball]] | None:
        entry = self._entries.get(match_id)
        if entry is not None and entry.max_seq == db_max_seq:
            return entry.cycle, list(entry.balls)
        return None

    def get_entry(self, match_id: str) -> _CycleCacheEntry | None:
        return self._entries.get(match_id)

    def store(
        self, match_id: str, cycle: int, max_seq: int, balls: list[Ball]
    ) -> None:
        self._entries[match_id] = _CycleCacheEntry(
            cycle=cycle,
            max_seq=max_seq,
            balls=tuple(balls),
        )

    def invalidate(self, match_id: str | None = None) -> None:
        if match_id is None:
            self._entries.clear()
        else:
            self._entries.pop(match_id, None)

    def _get_lock(self, match_id: str) -> asyncio.Lock:
        lock = self._locks.get(match_id)
        if lock is None:
            lock = asyncio.Lock()
            self._locks[match_id] = lock
        return lock

    async def _fetch_max_seq(self, session: AsyncSession) -> int:
        return int((await session.scalar(select(func.max(Ball.seq)))) or 0)

    async def _reload_from_session(
        self, session: AsyncSession, match_id: str
    ) -> tuple[int, int, list[Ball]]:
        max_seq = await self._fetch_max_seq(session)
        latest_cycle = await session.scalar(
            select(func.max(Ball.cycle)).where(Ball.match_id == match_id)
        )
        current_cycle = int(latest_cycle or 1)
        result = await session.execute(
            select(Ball)
            .where(Ball.match_id == match_id, Ball.cycle == current_cycle)
            .order_by(Ball.seq.asc())
        )
        return current_cycle, max_seq, list(result.scalars().all())

    async def load(
        self,
        match_id: str,
        *,
        session: AsyncSession | None = None,
        session_factory: async_sessionmaker[AsyncSession] | None = None,
    ) -> tuple[int, list[Ball]]:
        """Return `(cycle, balls)` guaranteed to be at least as fresh as DB `max(seq)`.

        Acquires the per-match lock BEFORE checking out a connection from
        `session_factory`, so concurrent requests never exhaust the DB pool while
        waiting on a reload (peak pool usage = 1 connection for all readers) and
        simultaneous requests after a new ball trigger only ONE full-cycle reload.
        """
        if session is None and session_factory is None:
            raise ValueError("Either session or session_factory must be provided.")

        lock = self._get_lock(match_id)
        async with lock:
            if session is not None:
                db_max_seq = await self._fetch_max_seq(session)
                fresh = self.get_if_fresh(match_id, db_max_seq)
                if fresh is not None:
                    return fresh
                cycle, max_seq, balls = await self._reload_from_session(session, match_id)
            else:
                # session_factory is guaranteed non-None by the guard above.
                assert_factory = session_factory
                if assert_factory is None:
                    raise ValueError("Either session or session_factory must be provided.")
                async with assert_factory() as db:
                    db_max_seq = await self._fetch_max_seq(db)
                    fresh = self.get_if_fresh(match_id, db_max_seq)
                    if fresh is not None:
                        return fresh
                    cycle, max_seq, balls = await self._reload_from_session(db, match_id)

            self.store(match_id, cycle, max_seq, balls)
            return cycle, list(balls)
