"""Grounded 'Ask the match' engine (SPEC section 7).

The LLM may ONLY choose an intent enum + optional player name.
All queries, numbers, evidence seqs, and final answer sentences come strictly from Python code.
"""

from __future__ import annotations

import re
from typing import Any

from app.cricket import (
    TEAMS_BY_MATCH,
    ball_label,
    ball_total_runs,
    compute_scorecard,
)
from app.llm import ALLOWED_ASK_INTENTS, LLMClient
from app.models import Ball

REFUSAL_OUT_OF_SCOPE = (
    "I can only answer questions about the current match data "
    "(score, run rate, top scorer, best bowler, partnership, last over, target, or player stats)."
)

# Common intents answered deterministically with ZERO LLM calls.
FAST_LOCAL_INTENTS = frozenset({"top_scorer", "score", "run_rate"})

_INJECTION_OR_OFFTOPIC_RE = re.compile(
    r"\b(?:ignore\b.*(?:rule|instruction|prompt)|system prompt|pretend|weather|rain|temperature|"
    r"forecast|who will win|predict\b|bet\b|odds|stock|election|president|joke)\b",
    re.IGNORECASE,
)


def _known_players(match_id: str, cycle_balls: list[Ball]) -> list[str]:
    names: list[str] = []
    team_pair = TEAMS_BY_MATCH.get(match_id)
    if team_pair:
        for team in team_pair:
            names.extend(team.players)
    for b in cycle_balls:
        for name in (b.striker, b.non_striker, b.bowler):
            if name not in names:
                names.append(name)
    return names


def _match_player_in_text(text: str, players: list[str]) -> str | None:
    lowered = text.lower()
    # Check full names first, then unambiguous last/first names.
    for player in players:
        if player.lower() in lowered:
            return player
    for player in players:
        parts = [p for p in player.lower().split() if len(p) >= 4]
        matches = [p for p in parts if re.search(rf"\b{re.escape(p)}\b", lowered)]
        if matches:
            return player
    return None


def _extract_unknown_player_candidate(question: str) -> str | None:
    # Handle patterns like "how did Virat bat", "stats for Dhoni", "Rohit stats".
    patterns = [
        r"(?:stats?\s+(?:for|of)|how\s+(?:did|is)|runs\s+(?:of|for|by)|wickets?\s+(?:of|for|by))\s+([A-Za-z][A-Za-z\s]{1,30})",
    ]
    for pat in patterns:
        m = re.search(pat, question, re.IGNORECASE)
        if m:
            candidate = m.group(1).strip(" ?.!,")
            candidate = re.sub(r"\b(?:batting|bowling|bat|bowl|doing|play|playing|score|scored|take|taken|stats?)\b.*$", "", candidate, flags=re.IGNORECASE).strip()
            if candidate:
                return candidate
    return None


def classify_intent_local(
    question: str,
    known_players: list[str],
) -> tuple[str, str | None]:
    """Deterministic fallback intent classifier used when LLM is disabled or fails."""
    q = question.strip().lower()
    if not q or _INJECTION_OR_OFFTOPIC_RE.search(q):
        return "unknown", None

    if "top scorer" in q or "highest scorer" in q or "most runs" in q or "leading run" in q:
        return "top_scorer", None
    if "best bowler" in q or "most wickets" in q or "top wicket" in q or "leading wicket" in q:
        return "best_bowler", None
    if "partnership" in q:
        return "partnership", None
    if "last over" in q or "previous over" in q or "recent over" in q or "this over" in q:
        return "last_over", None
    if "run rate" in q or "crr" in q or "rpo" in q:
        return "run_rate", None
    if "target" in q or "need to win" in q or "chasing" in q or "to chase" in q:
        return "target", None
    if any(k in q for k in ("stat", "how did", "how is", "runs by", "runs for", "runs of", "wickets by", "wickets for", "wickets of")):
        player = _match_player_in_text(question, known_players)
        return "player_stats", player or _extract_unknown_player_candidate(question)
    player = _match_player_in_text(question, known_players)
    if player:
        return "player_stats", player
    if any(k in q for k in ("score", "wickets", "overs", "who is winning")):
        return "score", None

    return "unknown", None


MAX_PROOF_BALLS = 12


def _serialize_proof_ball(ball: Ball) -> dict[str, Any]:
    return {
        "seq": int(ball.seq),
        "innings": int(ball.innings),
        "over": int(ball.over),
        "ball_in_over": int(ball.ball_in_over),
        "batter": str(ball.striker),
        "bowler": str(ball.bowler),
        "label": ball_label(ball),
    }


def _build_proof(summary: str, balls_newest_first: list[Ball]) -> dict[str, Any] | None:
    if not balls_newest_first:
        return None
    return {
        "summary": summary,
        "total": len(balls_newest_first),
        "balls": [_serialize_proof_ball(b) for b in balls_newest_first[:MAX_PROOF_BALLS]],
    }


def _bowling_proof_balls(bowler_balls: list[Ball]) -> list[Ball]:
    """Bowler's wicket balls (excluding run outs), then runs-conceded balls (excluding byes/leg-byes)."""
    wicket_balls = [
        b for b in bowler_balls if b.wicket_type is not None and b.wicket_type != "run_out"
    ]
    wicket_seqs = {int(b.seq) for b in wicket_balls}
    conceded_balls = [
        b
        for b in bowler_balls
        if int(b.seq) not in wicket_seqs
        and b.extra_type not in {"bye", "legbye"}
        and ball_total_runs(b) > 0
    ]
    ordered = list(reversed(wicket_balls)) + list(reversed(conceded_balls))
    return ordered if ordered else list(reversed(bowler_balls))


def _plural(count: int, singular: str, plural: str | None = None) -> str:
    return singular if count == 1 else (plural or f"{singular}s")


def _asks_about_bowling(question: str) -> bool:
    return bool(re.search(r"\b(?:bowl|bowled|bowling|wicket|wickets|economy|conced)\b", question, re.IGNORECASE))


def answer_from_data(
    intent: str,
    player_name: str | None,
    match_id: str,
    cycle_balls: list[Ball],
    *,
    prefer_bowling: bool = False,
) -> dict[str, Any]:
    """Compute a grounded answer, evidence seqs, and optional proof strictly from stored balls."""
    if intent == "unknown":
        return {"answer": REFUSAL_OUT_OF_SCOPE, "evidence": []}

    if not cycle_balls:
        return {
            "answer": "No deliveries have been bowled in the current match yet, so I can't answer that.",
            "evidence": [],
        }

    scorecard = compute_scorecard(cycle_balls, match_id=match_id)
    active_innings_num = scorecard["innings"]
    active_balls = [b for b in cycle_balls if b.innings == active_innings_num]
    if not active_balls:
        # During innings break, answer innings-level stats using innings 1 balls.
        active_innings_num = 1
        active_balls = [b for b in cycle_balls if b.innings == 1]

    inn = next(
        (i for i in scorecard["inningsList"] if i["innings"] == active_innings_num),
        scorecard["inningsList"][0],
    )

    if intent == "score":
        latest_six = active_balls[-6:]
        evidence = [int(active_balls[-1].seq)]
        target_part = f" Target is {scorecard['target']}." if scorecard["target"] is not None else ""
        proof = _build_proof(
            f"{inn['runs']}/{inn['wickets']} in {inn['overs']} overs",
            list(reversed(latest_six)),
        )
        result: dict[str, Any] = {
            "answer": (
                f"{inn['battingTeam']} are {inn['runs']}/{inn['wickets']} "
                f"after {inn['overs']} overs (run rate {inn['runRate']:.2f}).{target_part}"
            ),
            "evidence": evidence,
        }
        if proof is not None:
            result["proof"] = proof
        return result

    if intent == "run_rate":
        latest_six = active_balls[-6:]
        proof = _build_proof(
            f"{inn['runRate']:.2f} rpo ({inn['runs']} runs in {inn['overs']} overs)",
            list(reversed(latest_six)),
        )
        result = {
            "answer": (
                f"The current run rate is {inn['runRate']:.2f} "
                f"({inn['runs']} runs in {inn['overs']} overs)."
            ),
            "evidence": [int(b.seq) for b in latest_six],
        }
        if proof is not None:
            result["proof"] = proof
        return result

    if intent == "target":
        if scorecard["target"] is None:
            return {
                "answer": "There is no target yet because the first innings is still in progress.",
                "evidence": [int(active_balls[-1].seq)],
            }
        inn1 = scorecard["inningsList"][0]
        inn2 = scorecard["inningsList"][1] if len(scorecard["inningsList"]) > 1 else None
        inn1_balls = [b for b in cycle_balls if b.innings == 1]
        proof = _build_proof(
            f"Target {scorecard['target']} ({inn1['runs']}/{inn1['wickets']} in {inn1['overs']} overs)",
            list(reversed(inn1_balls[-6:])),
        )
        if inn2 is not None:
            needed = max(0, scorecard["target"] - inn2["runs"])
            result = {
                "answer": (
                    f"The target is {scorecard['target']} (after {inn1['battingTeam']} scored "
                    f"{inn1['runs']}/{inn1['wickets']}). {inn2['battingTeam']} need {needed} more runs."
                ),
                "evidence": [int(b.seq) for b in inn1_balls][-3:]
                + ([int(active_balls[-1].seq)] if inn2["legalBalls"] > 0 else []),
            }
        else:
            result = {
                "answer": f"The target is {scorecard['target']}.",
                "evidence": [int(active_balls[-1].seq)],
            }
        if proof is not None:
            result["proof"] = proof
        return result

    if intent == "top_scorer":
        # Check across all batters who have batted in the current cycle, keeping each batter's innings.
        all_batters = [
            (innings["innings"], b)
            for innings in scorecard["inningsList"]
            for b in innings["batting"]
        ]
        if not all_batters:
            return {"answer": "No batting stats are available yet.", "evidence": []}
        top_inn_num, top = max(all_batters, key=lambda pair: (pair[1]["runs"], -pair[1]["balls"]))
        top_inn_balls = [b for b in cycle_balls if b.innings == top_inn_num]
        balls_faced = [
            b for b in top_inn_balls if b.striker == top["name"] and b.extra_type != "wide"
        ]
        evidence = [
            int(b.seq)
            for b in top_inn_balls
            if b.striker == top["name"] and b.runs_bat > 0 and b.extra_type not in {"bye", "legbye"}
        ]
        if not evidence:
            evidence = [int(b.seq) for b in balls_faced][:5]
        proof = _build_proof(
            f"{top['runs']} {_plural(top['runs'], 'run')} from {top['balls']} {_plural(top['balls'], 'ball')}",
            list(reversed(balls_faced)),
        )
        result = {
            "answer": (
                f"Top scorer is {top['name']} with {top['runs']} runs off "
                f"{top['balls']} balls ({top['fours']} fours, {top['sixes']} sixes)."
            ),
            "evidence": evidence[-10:],
        }
        if proof is not None:
            result["proof"] = proof
        return result

    if intent == "best_bowler":
        all_bowlers = [
            (innings["innings"], bw)
            for innings in scorecard["inningsList"]
            for bw in innings["bowling"]
        ]
        if not all_bowlers:
            return {"answer": "No bowling stats are available yet.", "evidence": []}
        best_inn_num, best = max(
            all_bowlers, key=lambda pair: (pair[1]["wickets"], -pair[1]["runs"], pair[1]["legalBalls"])
        )
        bowler_inn_balls = [
            b for b in cycle_balls if b.innings == best_inn_num and b.bowler == best["name"]
        ]
        evidence = [
            int(b.seq)
            for b in bowler_inn_balls
            if b.wicket_type is not None and b.wicket_type != "run_out"
        ]
        if not evidence:
            evidence = [int(b.seq) for b in bowler_inn_balls][-6:]
        proof_balls = _bowling_proof_balls(bowler_inn_balls)
        proof = _build_proof(
            f"{best['wickets']} {_plural(best['wickets'], 'wicket')}, {best['runs']} runs in {best['overs']} overs",
            proof_balls,
        )
        result = {
            "answer": (
                f"Best bowler is {best['name']} with {best['wickets']} wicket"
                f"{'s' if best['wickets'] != 1 else ''} for {best['runs']} runs "
                f"in {best['overs']} overs (economy {best['economy']:.2f})."
            ),
            "evidence": evidence[-10:],
        }
        if proof is not None:
            result["proof"] = proof
        return result

    if intent == "partnership":
        # Walk backwards from the end of active innings until the last wicket fell.
        partnership_balls: list[Ball] = []
        for b in reversed(active_balls):
            if b.wicket_type is not None:
                break
            partnership_balls.append(b)
        partnership_balls.reverse()
        runs = sum(ball_total_runs(b) for b in partnership_balls)
        legal_balls = sum(1 for b in partnership_balls if b.legal)
        pair_label = f"{scorecard['striker']} & {scorecard['nonStriker']}"
        proof = _build_proof(
            f"{runs} {_plural(runs, 'run')} from {legal_balls} legal {_plural(legal_balls, 'ball')}",
            list(reversed(partnership_balls)),
        )
        result = {
            "answer": (
                f"The current partnership ({pair_label}) is {runs} runs "
                f"off {legal_balls} legal balls."
            ),
            "evidence": [int(b.seq) for b in partnership_balls[-10:]],
        }
        if proof is not None:
            result["proof"] = proof
        return result

    if intent == "last_over":
        latest_over = active_balls[-1].over
        over_balls = [b for b in active_balls if b.over == latest_over]
        runs = sum(ball_total_runs(b) for b in over_balls)
        wkts = sum(1 for b in over_balls if b.wicket_type is not None)
        labels = ", ".join(ball_label(b) for b in over_balls)
        proof = _build_proof(
            f"{runs} {_plural(runs, 'run')}, {wkts} {_plural(wkts, 'wicket')} from {len(over_balls)} {_plural(len(over_balls), 'delivery', 'deliveries')}",
            list(reversed(over_balls)),
        )
        result = {
            "answer": (
                f"Innings {active_innings_num}, over {latest_over} ({over_balls[0].bowler}): "
                f"{runs} runs, {wkts} wicket{'s' if wkts != 1 else ''} [{labels}]."
            ),
            "evidence": [int(b.seq) for b in over_balls],
        }
        if proof is not None:
            result["proof"] = proof
        return result

    if intent == "player_stats":
        if not player_name:
            return {
                "answer": "Please mention a player name from the current match to look up stats.",
                "evidence": [],
            }
        known = _known_players(match_id, cycle_balls)
        matched = _match_player_in_text(player_name, known)
        if not matched:
            return {
                "answer": f"I couldn't find stats for '{player_name}' in this match.",
                "evidence": [],
            }

        bat_entry = next(
            (
                (innings["innings"], b)
                for innings in scorecard["inningsList"]
                for b in innings["batting"]
                if b["name"] == matched
            ),
            None,
        )
        bowl_entry = next(
            (
                (innings["innings"], bw)
                for innings in scorecard["inningsList"]
                for bw in innings["bowling"]
                if bw["name"] == matched
            ),
            None,
        )
        bat_stat = bat_entry[1] if bat_entry else None
        bowl_stat = bowl_entry[1] if bowl_entry else None
        if not bat_stat and not bowl_stat:
            return {
                "answer": f"{matched} hasn't batted or bowled in the current cycle yet.",
                "evidence": [],
            }

        parts: list[str] = []
        has_bat = bool(bat_stat and (bat_stat["balls"] > 0 or bat_stat["runs"] > 0 or bat_stat["out"]))
        has_bowl = bool(bowl_stat and (bowl_stat["legalBalls"] > 0 or bowl_stat["runs"] > 0))
        if has_bat and bat_stat:
            status_txt = f"out ({bat_stat['dismissal']})" if bat_stat["out"] else "not out"
            parts.append(
                f"batted for {bat_stat['runs']} off {bat_stat['balls']} balls ({status_txt})"
            )
        if has_bowl and bowl_stat:
            parts.append(
                f"bowled {bowl_stat['overs']} ov for {bowl_stat['runs']} runs and "
                f"{bowl_stat['wickets']} wicket{'s' if bowl_stat['wickets'] != 1 else ''}"
            )
        if not parts:
            return {
                "answer": f"{matched} has no completed batting or bowling stats yet.",
                "evidence": [],
            }

        evidence = [
            int(b.seq)
            for b in cycle_balls
            if matched in (b.striker, b.bowler) or b.player_out == matched
        ][-10:]

        proof: dict[str, Any] | None = None
        if (prefer_bowling or not has_bat) and has_bowl and bowl_entry and bowl_stat:
            bowl_inn_num = bowl_entry[0]
            bowler_inn_balls = [
                b for b in cycle_balls if b.innings == bowl_inn_num and b.bowler == matched
            ]
            proof = _build_proof(
                f"{bowl_stat['wickets']} {_plural(bowl_stat['wickets'], 'wicket')}, {bowl_stat['runs']} runs in {bowl_stat['overs']} overs",
                _bowling_proof_balls(bowler_inn_balls),
            )
        elif has_bat and bat_entry and bat_stat:
            bat_inn_num = bat_entry[0]
            balls_faced = [
                b
                for b in cycle_balls
                if b.innings == bat_inn_num and b.striker == matched and b.extra_type != "wide"
            ]
            proof = _build_proof(
                f"{bat_stat['runs']} {_plural(bat_stat['runs'], 'run')} from {bat_stat['balls']} {_plural(bat_stat['balls'], 'ball')}",
                list(reversed(balls_faced)),
            )

        result = {
            "answer": f"{matched}: {'; '.join(parts)}.",
            "evidence": evidence,
        }
        if proof is not None:
            result["proof"] = proof
        return result

    return {"answer": REFUSAL_OUT_OF_SCOPE, "evidence": []}


async def ask_the_match(
    question: str,
    match_id: str,
    cycle_balls: list[Ball],
    llm_client: LLMClient | None = None,
) -> dict[str, Any]:
    """Classify the question (refusing injection/off-topic first) and compute grounded answer."""
    if _INJECTION_OR_OFFTOPIC_RE.search(question):
        return {"answer": REFUSAL_OUT_OF_SCOPE, "evidence": []}

    known = _known_players(match_id, cycle_balls)
    local_intent, local_player = classify_intent_local(question, known)

    # Common intents (top scorer, score, run rate) ALWAYS work with zero LLM calls.
    if local_intent in FAST_LOCAL_INTENTS:
        return answer_from_data(local_intent, local_player, match_id, cycle_balls)

    intent: str | None = None
    player: str | None = None

    if llm_client is not None and llm_client.enabled:
        classified = await llm_client.classify_intent(question, known)
        if classified is not None:
            candidate_intent = str(classified.get("intent", "")).strip().lower()
            if candidate_intent in ALLOWED_ASK_INTENTS:
                intent = candidate_intent
                player = classified.get("player")

    if intent is None:
        intent, player = local_intent, local_player

    prefer_bowling = _asks_about_bowling(question)
    return answer_from_data(
        intent, player, match_id, cycle_balls, prefer_bowling=prefer_bowling
    )
