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


def answer_from_data(
    intent: str,
    player_name: str | None,
    match_id: str,
    cycle_balls: list[Ball],
) -> dict[str, Any]:
    """Compute a grounded answer and supporting ball seqs purely from stored balls."""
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
        evidence = [int(active_balls[-1].seq)]
        target_part = f" Target is {scorecard['target']}." if scorecard["target"] is not None else ""
        return {
            "answer": (
                f"{inn['battingTeam']} are {inn['runs']}/{inn['wickets']} "
                f"after {inn['overs']} overs (run rate {inn['runRate']:.2f}).{target_part}"
            ),
            "evidence": evidence,
        }

    if intent == "run_rate":
        return {
            "answer": (
                f"The current run rate is {inn['runRate']:.2f} "
                f"({inn['runs']} runs in {inn['overs']} overs)."
            ),
            "evidence": [int(b.seq) for b in active_balls[-6:]],
        }

    if intent == "target":
        if scorecard["target"] is None:
            return {
                "answer": "There is no target yet because the first innings is still in progress.",
                "evidence": [int(active_balls[-1].seq)],
            }
        inn1 = scorecard["inningsList"][0]
        inn2 = scorecard["inningsList"][1] if len(scorecard["inningsList"]) > 1 else None
        if inn2 is not None:
            needed = max(0, scorecard["target"] - inn2["runs"])
            return {
                "answer": (
                    f"The target is {scorecard['target']} (after {inn1['battingTeam']} scored "
                    f"{inn1['runs']}/{inn1['wickets']}). {inn2['battingTeam']} need {needed} more runs."
                ),
                "evidence": [int(b.seq) for b in cycle_balls if b.innings == 1][-3:]
                + ([int(active_balls[-1].seq)] if inn2["legalBalls"] > 0 else []),
            }
        return {
            "answer": f"The target is {scorecard['target']}.",
            "evidence": [int(active_balls[-1].seq)],
        }

    if intent == "top_scorer":
        # Check across all batters who have batted in the current cycle.
        all_batters = [b for innings in scorecard["inningsList"] for b in innings["batting"]]
        if not all_batters:
            return {"answer": "No batting stats are available yet.", "evidence": []}
        top = max(all_batters, key=lambda b: (b["runs"], -b["balls"]))
        evidence = [
            int(b.seq)
            for b in cycle_balls
            if b.striker == top["name"] and b.runs_bat > 0 and b.extra_type not in {"bye", "legbye"}
        ]
        if not evidence:
            evidence = [int(b.seq) for b in cycle_balls if b.striker == top["name"]][:5]
        return {
            "answer": (
                f"Top scorer is {top['name']} with {top['runs']} runs off "
                f"{top['balls']} balls ({top['fours']} fours, {top['sixes']} sixes)."
            ),
            "evidence": evidence[-10:],
        }

    if intent == "best_bowler":
        all_bowlers = [bw for innings in scorecard["inningsList"] for bw in innings["bowling"]]
        if not all_bowlers:
            return {"answer": "No bowling stats are available yet.", "evidence": []}
        best = max(all_bowlers, key=lambda bw: (bw["wickets"], -bw["runs"], bw["legalBalls"]))
        evidence = [
            int(b.seq)
            for b in cycle_balls
            if b.bowler == best["name"] and b.wicket_type is not None and b.wicket_type != "run_out"
        ]
        if not evidence:
            evidence = [int(b.seq) for b in cycle_balls if b.bowler == best["name"]][-6:]
        return {
            "answer": (
                f"Best bowler is {best['name']} with {best['wickets']} wicket"
                f"{'s' if best['wickets'] != 1 else ''} for {best['runs']} runs "
                f"in {best['overs']} overs (economy {best['economy']:.2f})."
            ),
            "evidence": evidence[-10:],
        }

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
        return {
            "answer": (
                f"The current partnership ({pair_label}) is {runs} runs "
                f"off {legal_balls} legal balls."
            ),
            "evidence": [int(b.seq) for b in partnership_balls[-10:]],
        }

    if intent == "last_over":
        latest_over = active_balls[-1].over
        over_balls = [b for b in active_balls if b.over == latest_over]
        runs = sum(ball_total_runs(b) for b in over_balls)
        wkts = sum(1 for b in over_balls if b.wicket_type is not None)
        labels = ", ".join(ball_label(b) for b in over_balls)
        return {
            "answer": (
                f"Innings {active_innings_num}, over {latest_over} ({over_balls[0].bowler}): "
                f"{runs} runs, {wkts} wicket{'s' if wkts != 1 else ''} [{labels}]."
            ),
            "evidence": [int(b.seq) for b in over_balls],
        }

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

        bat_stat = next(
            (b for innings in scorecard["inningsList"] for b in innings["batting"] if b["name"] == matched),
            None,
        )
        bowl_stat = next(
            (bw for innings in scorecard["inningsList"] for bw in innings["bowling"] if bw["name"] == matched),
            None,
        )
        if not bat_stat and not bowl_stat:
            return {
                "answer": f"{matched} hasn't batted or bowled in the current cycle yet.",
                "evidence": [],
            }

        parts: list[str] = []
        if bat_stat and (bat_stat["balls"] > 0 or bat_stat["runs"] > 0 or bat_stat["out"]):
            status_txt = f"out ({bat_stat['dismissal']})" if bat_stat["out"] else "not out"
            parts.append(
                f"batted for {bat_stat['runs']} off {bat_stat['balls']} balls ({status_txt})"
            )
        if bowl_stat and (bowl_stat["legalBalls"] > 0 or bowl_stat["runs"] > 0):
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
        return {
            "answer": f"{matched}: {'; '.join(parts)}.",
            "evidence": evidence,
        }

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

    return answer_from_data(intent, player, match_id, cycle_balls)
