"""Batched lookahead commentary worker with DB content-key cache and strict validation.

- Prefetches commentary ahead of play in batches of 20 balls (Gemini only).
- Validates every generated line against its ball (outcome, players, no ungrounded numbers).
- Saves validated lines in `commentary_cache` keyed by ball content so loops/restarts reuse them.
- Live balls immediately use the cached line if ready, otherwise a template — never delays the feed.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import re
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.demo_match import delivery_content_key, script_hash as compute_script_hash
from app.llm import LLMClient
from app.models import Ball, Commentary, CommentaryCache
from app.ws_hub import WebSocketHub

logger = logging.getLogger(__name__)

_NUMBER_RE = re.compile(r"\d+")
_WICKET_POSITIVE_RE = re.compile(
    r"\b(?:wicket|out|bowled|caught|lbw|stumped|run[\s-]out|gone|dismissed|falls|timber|strikes)\b",
    re.IGNORECASE,
)
_WICKET_FALSE_RE = re.compile(
    r"\b(?:wicket|dismissed|clean bowled|caught out|lbw|stumped|run[\s-]out|is out|got out)\b",
    re.IGNORECASE,
)
_BOUNDARY_FALSE_RE = re.compile(r"\b(?:four|six|boundary|maximum|over the ropes)\b", re.IGNORECASE)

_NUMBER_WORDS: dict[str, int] = {
    "zero": 0,
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
    "eleven": 11,
    "twelve": 12,
    "thirteen": 13,
    "fourteen": 14,
    "fifteen": 15,
    "sixteen": 16,
    "seventeen": 17,
    "eighteen": 18,
    "nineteen": 19,
    "twenty": 20,
    "thirty": 30,
    "forty": 40,
    "fifty": 50,
    "sixty": 60,
    "seventy": 70,
    "eighty": 80,
    "ninety": 90,
    "hundred": 100,
    "thousand": 1000,
}

_NUMBER_WORD_RE = re.compile(
    r"\b(" + "|".join(_NUMBER_WORDS.keys()) + r")\b",
    re.IGNORECASE,
)

_MILESTONE_CLAIM_RE = re.compile(
    r"\b(?:"
    r"half[\s-]century|century|ton|fifties|fifty|"
    r"hat[\s-]trick|hattrick|five[\s-]for|fifer|maiden|"
    r"nearing|approaching|brings\s+up|reaches|moves\s+to|"
    r"milestone|personal\s+best|record|fastest"
    r")\b",
    re.IGNORECASE,
)


def template_commentary(ball: dict[str, Any]) -> str:
    """Deterministic 1-line commentary built strictly from ball data."""
    striker = str(ball.get("striker", "Batter"))
    bowler = str(ball.get("bowler", "Bowler"))
    runs_bat = int(ball.get("runsBat", ball.get("runs_bat", 0)))
    extra_type = ball.get("extraType", ball.get("extra_type"))
    extra_runs = int(ball.get("extraRuns", ball.get("extra_runs", 0)))
    wicket_type = ball.get("wicketType", ball.get("wicket_type"))
    player_out = str(ball.get("playerOut") or ball.get("player_out") or striker)

    if wicket_type:
        dismissal = str(wicket_type).replace("_", " ")
        if wicket_type == "run_out":
            return f"WICKET! {player_out} is run out after sharp fielding!"
        return f"WICKET! {bowler} dismisses {player_out} ({dismissal})."
    if extra_type == "wide":
        extra_taken = max(0, extra_runs - 1)
        if extra_taken > 0:
            return f"Wide from {bowler}, plus {extra_taken} run taken."
        return f"Wide ball from {bowler}, extra run to the batting side."
    if extra_type == "noball":
        if runs_bat >= 4:
            return f"No-ball from {bowler} and {striker} puts it away for {runs_bat}!"
        if runs_bat > 0:
            return f"No-ball from {bowler}, {striker} takes {runs_bat} off the bat."
        return f"No-ball from {bowler}, free hit coming up."
    if extra_type == "bye":
        return f"{extra_runs} bye{'s' if extra_runs != 1 else ''} taken off {bowler}."
    if extra_type == "legbye":
        return f"{extra_runs} leg-bye{'s' if extra_runs != 1 else ''} taken off {bowler}."
    if runs_bat == 6:
        return f"SIX! {striker} launches {bowler} over the ropes!"
    if runs_bat == 4:
        return f"FOUR! {striker} finds the boundary off {bowler}."
    if runs_bat == 0:
        return f"Dot ball from {bowler} to {striker}, good tight line."
    return f"{striker} picks up {runs_bat} run{'s' if runs_bat != 1 else ''} off {bowler}."


def _requires_template_commentary(ball: dict[str, Any]) -> bool:
    return ball.get("extraType", ball.get("extra_type")) in {
        "wide",
        "noball",
        "bye",
        "legbye",
    }


def has_ungrounded_numbers(text: str, ball: dict[str, Any]) -> bool:
    """Reject commentary that introduces digits absent from the ball data."""
    runs_bat = int(ball.get("runsBat", ball.get("runs_bat", 0)))
    extra_runs = int(ball.get("extraRuns", ball.get("extra_runs", 0)))
    allowed = {
        str(runs_bat),
        str(extra_runs),
        str(int(ball.get("over", 0))),
        str(int(ball.get("ballInOver", ball.get("ball_in_over", 0)))),
        str(max(0, extra_runs - 1)),
        str(runs_bat + extra_runs),
    }
    found = _NUMBER_RE.findall(text)
    return any(num not in allowed for num in found)


def has_ungrounded_number_words_or_milestones(text: str, ball: dict[str, Any]) -> bool:
    """Reject milestone claims or number words not supported by the single ball."""
    if _MILESTONE_CLAIM_RE.search(text):
        return True

    runs_bat = int(ball.get("runsBat", ball.get("runs_bat", 0)))
    extra_runs = int(ball.get("extraRuns", ball.get("extra_runs", 0)))
    allowed_values = {
        runs_bat,
        extra_runs,
        max(0, extra_runs - 1),
        runs_bat + extra_runs,
    }
    for word in _NUMBER_WORD_RE.findall(text):
        if _NUMBER_WORDS[word.lower()] not in allowed_values:
            return True
    return False


def _mentions_ball_player(text: str, ball: dict[str, Any]) -> bool:
    lowered = text.lower()
    names = [
        str(ball.get("striker", "")),
        str(ball.get("bowler", "")),
        str(ball.get("playerOut") or ball.get("player_out") or ""),
    ]
    for name in names:
        for part in name.lower().split():
            if len(part) >= 3 and re.search(rf"\b{re.escape(part)}\b", lowered):
                return True
    return False


def _matches_ball_outcome(
    line: str,
    lowered: str,
    runs_bat: int,
    extra_type: Any,
    wicket_type: Any,
) -> bool:
    if wicket_type:
        if not _WICKET_POSITIVE_RE.search(line):
            return False
    elif _WICKET_FALSE_RE.search(line):
        return False

    if extra_type == "wide":
        return "wide" in lowered
    if extra_type == "noball":
        return any(tok in lowered for tok in ("no-ball", "no ball", "noball", "free hit"))
    if extra_type == "bye":
        return "bye" in lowered and "leg-bye" not in lowered and "leg bye" not in lowered
    if extra_type == "legbye":
        return any(tok in lowered for tok in ("leg-bye", "leg bye", "legbye"))
    if wicket_type:
        return True
    if runs_bat == 6:
        return any(tok in lowered for tok in ("six", "6", "maximum", "over the ropes"))
    if runs_bat == 4:
        return any(tok in lowered for tok in ("four", "4", "boundary", "fence"))
    if runs_bat == 0 and _BOUNDARY_FALSE_RE.search(line):
        return False
    return True


def validate_commentary_line(text: str, ball: dict[str, Any]) -> bool:
    """Verify a generated commentary line accurately matches its delivery."""
    if not text or not isinstance(text, str):
        return False
    line = text.strip()
    if not line or "\n" in line or len(line) > 180:
        return False
    if has_ungrounded_numbers(line, ball) or has_ungrounded_number_words_or_milestones(line, ball):
        return False

    runs_bat = int(ball.get("runsBat", ball.get("runs_bat", 0)))
    extra_type = ball.get("extraType", ball.get("extra_type"))
    wicket_type = ball.get("wicketType", ball.get("wicket_type"))

    if not _matches_ball_outcome(line, line.lower(), runs_bat, extra_type, wicket_type):
        return False
    return _mentions_ball_player(line, ball)


def ball_signature(ball: dict[str, Any]) -> str:
    """Stable content key for a delivery (excludes seq and cycle)."""
    return delivery_content_key(ball)


class CommentaryWorker:
    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        hub: WebSocketHub,
        llm_client: LLMClient | None = None,
        daily_cap: int = 90,
        batch_size: int = 20,
        max_queue_size: int = 200,
        llm_timeout_seconds: float = 10.0,
        script: tuple[dict[str, Any], ...] | list[dict[str, Any]] | None = None,
    ) -> None:
        self.session_factory = session_factory
        self.hub = hub
        self.llm = llm_client
        self.daily_cap = daily_cap
        self.batch_size = max(1, batch_size)
        self.llm_timeout_seconds = llm_timeout_seconds
        self.script = list(script) if script is not None else []
        self.script_hash = compute_script_hash(self.script) if self.script else ""
        self._queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=max_queue_size)
        self._prefetch_queue: asyncio.Queue[int] = asyncio.Queue(maxsize=16)
        self._cache: dict[str, str] = {}
        self._inflight_batches: set[int] = set()
        self._live_task: asyncio.Task[None] | None = None
        self._prefetch_task: asyncio.Task[None] | None = None

    def start(self) -> None:
        if self._live_task is None or self._live_task.done():
            self._live_task = asyncio.create_task(self._run_live())
        if self._prefetch_task is None or self._prefetch_task.done():
            self._prefetch_task = asyncio.create_task(self._run_prefetch())

    async def stop(self) -> None:
        for task_attr in ("_live_task", "_prefetch_task"):
            task = getattr(self, task_attr)
            if task is not None:
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await task
                setattr(self, task_attr, None)

    def enqueue(self, ball_payload: dict[str, Any]) -> None:
        """Fire-and-forget enqueue; falls back to template immediately if queue is full."""
        try:
            self._queue.put_nowait(ball_payload)
        except asyncio.QueueFull:
            seq = int(ball_payload["seq"])
            match_id = str(ball_payload["matchId"])
            text = template_commentary(ball_payload)
            logger.warning("Commentary queue full; emitting template fallback for seq=%s", seq)
            event = {
                "type": "commentary",
                "ballSeq": seq,
                "matchId": match_id,
                "text": text,
                "source": "template",
            }
            self.hub.broadcast(match_id, event)
            with contextlib.suppress(RuntimeError):
                loop = asyncio.get_running_loop()
                loop.create_task(
                    self._persist_commentary(seq, text, "template", ball_payload)
                )

    async def _persist_commentary(
        self, seq: int, text: str, source: str, ball: dict[str, Any]
    ) -> None:
        try:
            async with self.session_factory() as session:
                existing = await session.get(Commentary, seq)
                if existing is None:
                    session.add(Commentary(ball_seq=seq, text=text, source=source))
                    await session.commit()
                elif _requires_template_commentary(ball) and (
                    existing.text != text or existing.source != "template"
                ):
                    existing.text = text
                    existing.source = "template"
                    await session.commit()
        except Exception:
            logger.exception("Failed persisting template fallback commentary for seq=%s", seq)

    def request_prefetch(self, start_index: int) -> None:
        """Schedule a non-blocking lookahead prefetch starting near `start_index`."""
        if not self.script:
            return
        aligned = (max(0, start_index) // self.batch_size) * self.batch_size
        if aligned >= len(self.script) or aligned in self._inflight_batches:
            return
        self._inflight_batches.add(aligned)
        try:
            self._prefetch_queue.put_nowait(aligned)
        except asyncio.QueueFull:
            self._inflight_batches.discard(aligned)

    async def _lookup_cached_text(self, content_key: str) -> str | None:
        if content_key in self._cache:
            return self._cache[content_key]
        async with self.session_factory() as session:
            row = await session.get(CommentaryCache, content_key)
            if row is not None and row.source == "llm":
                self._cache[content_key] = row.text
                return row.text
        return None

    async def _lookup_cached_keys(self, keys: list[str]) -> dict[str, str]:
        found: dict[str, str] = {}
        missing: list[str] = []
        for key in keys:
            if key in self._cache:
                found[key] = self._cache[key]
            else:
                missing.append(key)
        if missing:
            async with self.session_factory() as session:
                result = await session.execute(
                    select(CommentaryCache).where(
                        CommentaryCache.content_key.in_(missing),
                        CommentaryCache.source == "llm",
                    )
                )
                for row in result.scalars().all():
                    self._cache[row.content_key] = row.text
                    found[row.content_key] = row.text
        return found

    async def _save_template_cache(
        self, content_key: str, ball: dict[str, Any]
    ) -> str:
        text = template_commentary(ball)
        self._cache[content_key] = text
        async with self.session_factory() as session:
            row = await session.get(CommentaryCache, content_key)
            if row is None:
                session.add(
                    CommentaryCache(
                        content_key=content_key, text=text, source="template"
                    )
                )
                await session.commit()
            elif row.text != text or row.source != "template":
                row.text = text
                row.source = "template"
                await session.commit()
        return text

    async def prefetch_batch(self, start_index: int) -> int:
        """Generate & persist validated Gemini commentary for one 20-ball batch.

        Returns the number of new validated lines saved to `commentary_cache`.
        """
        if not self.script:
            return 0

        chunk = self.script[start_index : start_index + self.batch_size]
        if not chunk:
            return 0

        keyed_balls = [
            (delivery_content_key(ball, self.script_hash or None), ball) for ball in chunk
        ]
        for key, ball in keyed_balls:
            if _requires_template_commentary(ball):
                await self._save_template_cache(key, ball)

        llm_balls = [
            (key, ball)
            for key, ball in keyed_balls
            if not _requires_template_commentary(ball)
        ]
        if not llm_balls or self.llm is None:
            return 0
        cached = await self._lookup_cached_keys([key for key, _ in llm_balls])
        uncached = [(key, ball) for key, ball in llm_balls if key not in cached]
        if not uncached:
            return 0

        # Check Gemini commentary budget / RPM before invoking.
        if hasattr(self.llm, "can_use") and not self.llm.can_use("gemini", "commentary"):
            return 0

        generated: dict[int, str] = await self.llm.generate_commentary_batch(
            [ball for _, ball in uncached],
            timeout_seconds=self.llm_timeout_seconds,
        )
        if not generated:
            return 0

        saved = 0
        async with self.session_factory() as session:
            for idx, (content_key, ball) in enumerate(uncached):
                line = generated.get(idx)
                if not line or not validate_commentary_line(line, ball):
                    continue
                existing = await session.get(CommentaryCache, content_key)
                if existing is None:
                    session.add(CommentaryCache(content_key=content_key, text=line, source="llm"))
                    saved += 1
                self._cache[content_key] = line
            if saved:
                await session.commit()
        return saved

    async def generate_for_ball(self, ball: dict[str, Any]) -> tuple[str, str]:
        """Return cached validated LLM line if ready, else immediate template fallback."""
        content_key = delivery_content_key(ball, self.script_hash or None)
        if _requires_template_commentary(ball):
            return await self._save_template_cache(content_key, ball), "template"
        cached = await self._lookup_cached_text(content_key)
        if cached:
            return cached, "llm"
        return template_commentary(ball), "template"

    async def process_ball(self, ball: dict[str, Any]) -> dict[str, Any]:
        seq = int(ball["seq"])
        match_id = str(ball["matchId"])
        text, source = await self.generate_for_ball(ball)

        async with self.session_factory() as session:
            existing = await session.get(Commentary, seq)
            if existing is None:
                session.add(Commentary(ball_seq=seq, text=text, source=source))
                await session.commit()
            elif _requires_template_commentary(ball) and (
                existing.text != text or existing.source != "template"
            ):
                existing.text = text
                existing.source = "template"
                await session.commit()
            else:
                text, source = existing.text, existing.source

        # Never use "type": "ball" or "seq" on commentary WS messages (SPEC section 5).
        event = {
            "type": "commentary",
            "ballSeq": seq,
            "matchId": match_id,
            "text": text,
            "source": source,
        }
        self.hub.broadcast(match_id, event)
        return event

    async def _run_live(self) -> None:
        try:
            while True:
                ball = await self._queue.get()
                try:
                    await self.process_ball(ball)
                except Exception:
                    logger.exception("Commentary processing failed for ball seq=%s", ball.get("seq"))
        except asyncio.CancelledError:
            pass

    async def _run_prefetch(self) -> None:
        try:
            while True:
                aligned_start = await self._prefetch_queue.get()
                try:
                    await self.prefetch_batch(aligned_start)
                except Exception:
                    logger.exception("Commentary batch prefetch failed at index=%d", aligned_start)
                finally:
                    self._inflight_batches.discard(aligned_start)
        except asyncio.CancelledError:
            pass


async def get_recent_commentary(
    session_factory: async_sessionmaker[AsyncSession],
    limit: int = 180,
) -> list[dict[str, Any]]:
    async with session_factory() as session:
        result = await session.execute(
            select(Commentary, Ball)
            .join(Ball, Commentary.ball_seq == Ball.seq)
            .order_by(Commentary.ball_seq.desc())
            .limit(limit)
        )
        rows = list(result.all())
        changed = False
        items = []
        for row, ball in rows:
            if ball.extra_type in {"wide", "noball", "bye", "legbye"}:
                expected = template_commentary(
                    {
                        "striker": ball.striker,
                        "bowler": ball.bowler,
                        "runsBat": ball.runs_bat,
                        "extraType": ball.extra_type,
                        "extraRuns": ball.extra_runs,
                    }
                )
                if row.text != expected or row.source != "template":
                    row.text = expected
                    row.source = "template"
                    changed = True
            items.append(
                {
                    "ballSeq": int(row.ball_seq),
                    "text": row.text,
                    "source": row.source,
                }
            )
        if changed:
            await session.commit()
    items.reverse()
    return items
