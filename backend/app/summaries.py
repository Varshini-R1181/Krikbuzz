"""Innings summary with 3 code-selected highlights, strict grounding validation, and reuse.

Rules:
- Code picks all 3 highlights and every number (top scorer, best bowler, biggest over).
- LLM (Gemini only) may only phrase them.
- Reject unsupported numbers, number words, milestone claims, and unsupported proper names.
- Store one summary per (match_id, cycle, innings) and reuse text across identical cycles/restarts.
- Generate in the background; never delay live balls.
- Broadcast without a ball `seq` (uses `afterSeq` for placement in the feed).
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import logging
import re
from collections import defaultdict
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.cricket import ball_total_runs, compute_scorecard
from app.demo_match import delivery_content_key, script_hash as compute_script_hash
from app.models import Ball, InningsSummary
from app.ws_hub import WebSocketHub

logger = logging.getLogger(__name__)

_NUMBER_RE = re.compile(r"\d+(?:\.\d+)?")
_WORD_RE = re.compile(r"[A-Za-z]+(?:-[A-Za-z]+)*")
_CAP_WORD_RE = re.compile(r"\b[A-Z][a-z]{2,}\b")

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

_MILESTONE_RE = re.compile(
    r"\b(?:"
    r"half[\s-]century|century|ton|fifties|fifty|"
    r"hat[\s-]trick|hattrick|five[\s-]for|fifer|maiden|"
    r"record|fastest|highest[\s-]ever|world[\s-]record"
    r")\b",
    re.IGNORECASE,
)

# Safe capitalized English/cricket words that are NOT player/team names.
_SAFE_CAPITALIZED = frozenset(
    {
        "Innings",
        "Over",
        "Overs",
        "Runs",
        "Run",
        "Wicket",
        "Wickets",
        "Ball",
        "Balls",
        "Boundary",
        "Boundaries",
        "Four",
        "Fours",
        "Six",
        "Sixes",
        "Top",
        "Best",
        "Biggest",
        "Most",
        "Peak",
        "Scored",
        "Posted",
        "Finished",
        "Ended",
        "Concluded",
        "Delivered",
        "Took",
        "Claimed",
        "Picked",
        "Led",
        "Powered",
        "Anchored",
        "Produced",
        "Struck",
        "Conceding",
        "Giving",
        "After",
        "With",
        "From",
        "For",
        "The",
        "And",
        "That",
        "This",
        "They",
        "Their",
        "First",
        "Second",
        "Strong",
        "Solid",
        "Tidy",
        "Sharp",
        "Key",
        "Standout",
        "Total",
        "Economy",
        "Summary",
        "Highlights",
        "Team",
        "Side",
        "Bowling",
        "Batting",
        "Explosive",
        "Expensive",
        "Huge",
        "Big",
        "Late",
        "Early",
        "Final",
        "Complete",
        "Completed",
        "Closed",
        "Wrapped",
        "Sparked",
        "Set",
        "Paced",
        "Guided",
        "Shined",
        "Starred",
    }
)


def innings_content_key(
    innings_balls: list[Ball | dict[str, Any]],
    script_hash: str | None = None,
) -> str:
    """Deterministic SHA-256 over the ordered deliveries of an innings (ignores seq/cycle)."""
    keys = [delivery_content_key(b) for b in innings_balls]
    payload_obj: dict[str, Any] = {"balls": keys}
    if script_hash:
        payload_obj["script_hash"] = script_hash
    payload = json.dumps(payload_obj, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def pick_innings_highlights(
    match_id: str,
    cycle: int,
    innings_num: int,
    cycle_balls: list[Ball],
) -> dict[str, Any]:
    """Select headline facts and 3 highlights strictly from stored balls."""
    scorecard = compute_scorecard(cycle_balls, match_id=match_id, cycle=cycle)
    inn = next(
        (i for i in scorecard["inningsList"] if i["innings"] == innings_num),
        scorecard["inningsList"][0],
    )
    inn_balls = [b for b in cycle_balls if b.innings == innings_num]

    # 1. Top scorer
    if inn["batting"]:
        top = max(inn["batting"], key=lambda b: (b["runs"], -b["balls"]))
        top_scorer = {
            "name": top["name"],
            "runs": top["runs"],
            "balls": top["balls"],
            "fours": top["fours"],
            "sixes": top["sixes"],
        }
    else:
        top_scorer = {"name": "None", "runs": 0, "balls": 0, "fours": 0, "sixes": 0}

    # 2. Best bowler
    if inn["bowling"]:
        best = max(inn["bowling"], key=lambda bw: (bw["wickets"], -bw["runs"], bw["legalBalls"]))
        best_bowler = {
            "name": best["name"],
            "wickets": best["wickets"],
            "runs": best["runs"],
            "overs": best["overs"],
            "economy": best["economy"],
        }
    else:
        best_bowler = {"name": "None", "wickets": 0, "runs": 0, "overs": "0.0", "economy": 0.0}

    # 3. Biggest over (most total runs including extras)
    runs_by_over: dict[int, int] = defaultdict(int)
    wkts_by_over: dict[int, int] = defaultdict(int)
    bowler_by_over: dict[int, str] = {}
    for b in inn_balls:
        runs_by_over[b.over] += ball_total_runs(b)
        if b.wicket_type is not None:
            wkts_by_over[b.over] += 1
        bowler_by_over.setdefault(b.over, b.bowler)

    if runs_by_over:
        big_over_num = max(runs_by_over.keys(), key=lambda ov: (runs_by_over[ov], -ov))
        biggest_over = {
            "over": big_over_num,
            "bowler": bowler_by_over[big_over_num],
            "runs": runs_by_over[big_over_num],
            "wickets": wkts_by_over[big_over_num],
        }
    else:
        biggest_over = {"over": 1, "bowler": "None", "runs": 0, "wickets": 0}

    allowed_numbers: set[str] = {
        str(innings_num),
        str(inn["runs"]),
        str(inn["wickets"]),
        str(inn["overs"]),
        str(top_scorer["runs"]),
        str(top_scorer["balls"]),
        str(top_scorer["fours"]),
        str(top_scorer["sixes"]),
        str(best_bowler["wickets"]),
        str(best_bowler["runs"]),
        str(best_bowler["overs"]),
        str(biggest_over["over"]),
        str(biggest_over["runs"]),
        str(biggest_over["wickets"]),
        "3",
    }
    # Also allow integer parts of overs like "12" and "4" for "12.4".
    for ov_str in (str(inn["overs"]), str(best_bowler["overs"])):
        allowed_numbers.update(ov_str.split("."))

    allowed_int_values: set[int] = set()
    for n in allowed_numbers:
        if n.isdigit():
            allowed_int_values.add(int(n))

    allowed_name_tokens: set[str] = set()
    for raw_name in (
        inn["battingTeam"],
        inn["bowlingTeam"],
        inn["battingCode"],
        inn["bowlingCode"],
        top_scorer["name"],
        best_bowler["name"],
        biggest_over["bowler"],
    ):
        for part in str(raw_name).split():
            allowed_name_tokens.add(part.strip(".,!?:;()"))

    return {
        "innings": innings_num,
        "battingTeam": inn["battingTeam"],
        "bowlingTeam": inn["bowlingTeam"],
        "battingCode": inn["battingCode"],
        "bowlingCode": inn["bowlingCode"],
        "runs": inn["runs"],
        "wickets": inn["wickets"],
        "overs": inn["overs"],
        "runRate": inn["runRate"],
        "topScorer": top_scorer,
        "bestBowler": best_bowler,
        "biggestOver": biggest_over,
        "allowedNumbers": sorted(allowed_numbers),
        "allowedIntValues": sorted(allowed_int_values),
        "allowedNameTokens": sorted(allowed_name_tokens),
    }


def template_innings_summary(facts: dict[str, Any]) -> tuple[str, list[str]]:
    top = facts["topScorer"]
    best = facts["bestBowler"]
    big = facts["biggestOver"]

    headline = (
        f"Innings {facts['innings']} complete: {facts['battingTeam']} "
        f"{facts['runs']}/{facts['wickets']} ({facts['overs']} overs)."
    )
    h1 = (
        f"Top scorer: {top['name']} scored {top['runs']} runs off {top['balls']} balls "
        f"({top['fours']} fours, {top['sixes']} sixes)."
    )
    w_word = "wicket" if best["wickets"] == 1 else "wickets"
    h2 = (
        f"Best bowler: {best['name']} took {best['wickets']} {w_word} for "
        f"{best['runs']} runs in {best['overs']} overs."
    )
    big_w_word = "wicket" if big["wickets"] == 1 else "wickets"
    h3 = (
        f"Biggest over: Over {big['over']} ({big['bowler']}) produced "
        f"{big['runs']} runs and {big['wickets']} {big_w_word}."
    )
    return headline, [h1, h2, h3]


def validate_summary_text(
    headline: str,
    highlights: list[str],
    facts: dict[str, Any],
) -> bool:
    """Reject unsupported numbers, number words, milestone claims, or unknown proper names."""
    if not isinstance(headline, str) or not headline.strip():
        return False
    if not isinstance(highlights, list) or len(highlights) != 3:
        return False

    allowed_numbers = set(facts["allowedNumbers"])
    allowed_ints = set(facts["allowedIntValues"])
    allowed_names = set(facts["allowedNameTokens"])

    all_lines = [headline.strip(), *[str(h).strip() for h in highlights]]
    for line in all_lines:
        if not line or "\n" in line or len(line) > 180:
            return False
        if _MILESTONE_RE.search(line):
            return False
        # Every digit/decimal must appear in facts.
        for num in _NUMBER_RE.findall(line):
            if num not in allowed_numbers:
                return False
        # Every cardinal number word must match a numeric value in facts.
        for word in _WORD_RE.findall(line):
            low = word.lower()
            if low in _NUMBER_WORDS and _NUMBER_WORDS[low] not in allowed_ints:
                return False
        # Reject unsupported proper names (capitalized tokens not in facts or safe vocab).
        for cap in _CAP_WORD_RE.findall(line):
            if cap not in allowed_names and cap not in _SAFE_CAPITALIZED:
                return False

    return True


def _serialize_summary(row: InningsSummary, include_type: bool = False) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "matchId": row.match_id,
        "cycle": int(row.cycle),
        "innings": int(row.innings),
        "afterSeq": int(row.after_seq),
        "headline": row.headline,
        "highlights": json.loads(row.highlights_json),
        "source": row.source,
    }
    if include_type:
        payload["type"] = "summary"
    return payload


class InningsSummaryWorker:
    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        hub: WebSocketHub,
        llm_client: Any = None,
        llm_timeout_seconds: float = 5.0,
        max_queue_size: int = 32,
        script: tuple[dict[str, Any], ...] | list[dict[str, Any]] | None = None,
    ) -> None:
        self.session_factory = session_factory
        self.hub = hub
        self.llm = llm_client
        self.llm_timeout_seconds = llm_timeout_seconds
        self.script_hash = compute_script_hash(script) if script else ""
        self._queue: asyncio.Queue[tuple[str, int, int, int]] = asyncio.Queue(
            maxsize=max_queue_size
        )
        self._task: asyncio.Task[None] | None = None

    def start(self) -> None:
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self._run())

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
            self._task = None

    def enqueue(self, match_id: str, cycle: int, innings: int, after_seq: int) -> None:
        """Fire-and-forget enqueue; never blocks or delays live deliveries."""
        try:
            self._queue.put_nowait((match_id, cycle, innings, after_seq))
        except asyncio.QueueFull:
            logger.warning(
                "Summary queue full; skipping enqueue for %s cycle=%d innings=%d",
                match_id,
                cycle,
                innings,
            )

    async def generate_and_save(
        self,
        match_id: str,
        cycle: int,
        innings: int,
        after_seq: int,
    ) -> dict[str, Any] | None:
        # 1. Reuse existing summary for this exact (match_id, cycle, innings) (restart-safe).
        async with self.session_factory() as session:
            existing = (
                await session.execute(
                    select(InningsSummary).where(
                        InningsSummary.match_id == match_id,
                        InningsSummary.cycle == cycle,
                        InningsSummary.innings == innings,
                    )
                )
            ).scalar_one_or_none()
            if existing is not None:
                return _serialize_summary(existing, include_type=True)

            cycle_balls = list(
                (
                    await session.execute(
                        select(Ball)
                        .where(Ball.match_id == match_id, Ball.cycle == cycle)
                        .order_by(Ball.seq.asc())
                    )
                )
                .scalars()
                .all()
            )
            inn_balls = [b for b in cycle_balls if b.innings == innings]
            if not inn_balls:
                return None

            content_key = innings_content_key(inn_balls, self.script_hash or None)

            # 2. Reuse existing phrasing across identical replayed cycles (0 extra LLM calls!).
            identical = (
                await session.execute(
                    select(InningsSummary)
                    .where(
                        InningsSummary.match_id == match_id,
                        InningsSummary.content_key == content_key,
                    )
                    .order_by(InningsSummary.id.asc())
                )
            ).scalars().first()
            if identical is not None:
                headline = identical.headline
                highlights = json.loads(identical.highlights_json)
                source = identical.source
                reused_only = True
            else:
                reused_only = False

        if not reused_only:
            facts = pick_innings_highlights(match_id, cycle, innings, cycle_balls)
            headline, highlights = template_innings_summary(facts)
            source = "template"

            if self.llm is not None and hasattr(self.llm, "phrase_innings_summary"):
                if not hasattr(self.llm, "can_use") or self.llm.can_use("gemini", "summary"):
                    phrased = await self.llm.phrase_innings_summary(
                        facts,
                        timeout_seconds=self.llm_timeout_seconds,
                    )
                    if phrased and validate_summary_text(
                        phrased["headline"], phrased["highlights"], facts
                    ):
                        headline = phrased["headline"]
                        highlights = phrased["highlights"]
                        source = "llm"

        row = InningsSummary(
            match_id=match_id,
            cycle=cycle,
            innings=innings,
            after_seq=after_seq,
            content_key=content_key,
            headline=headline,
            highlights_json=json.dumps(highlights),
            source=source,
        )
        async with self.session_factory() as session:
            session.add(row)
            try:
                await session.commit()
                await session.refresh(row)
            except IntegrityError:
                await session.rollback()
                existing = (
                    await session.execute(
                        select(InningsSummary).where(
                            InningsSummary.match_id == match_id,
                            InningsSummary.cycle == cycle,
                            InningsSummary.innings == innings,
                        )
                    )
                ).scalar_one()
                return _serialize_summary(existing, include_type=True)

        # Never include "seq" or "type": "ball" on summary messages.
        event = _serialize_summary(row, include_type=True)
        self.hub.broadcast(match_id, event)
        return event

    async def _run(self) -> None:
        try:
            while True:
                match_id, cycle, innings, after_seq = await self._queue.get()
                try:
                    await self.generate_and_save(match_id, cycle, innings, after_seq)
                except Exception:
                    logger.exception(
                        "Failed generating innings summary for %s cycle=%d innings=%d",
                        match_id,
                        cycle,
                        innings,
                    )
        except asyncio.CancelledError:
            pass


async def list_innings_summaries(
    session_factory: async_sessionmaker[AsyncSession],
    match_id: str,
    limit: int = 24,
) -> list[dict[str, Any]]:
    async with session_factory() as session:
        rows = list(
            (
                await session.execute(
                    select(InningsSummary)
                    .where(InningsSummary.match_id == match_id)
                    .order_by(InningsSummary.after_seq.asc())
                    .limit(limit)
                )
            )
            .scalars()
            .all()
        )
    return [_serialize_summary(row, include_type=False) for row in rows]
