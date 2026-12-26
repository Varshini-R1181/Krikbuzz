"""Fixed, seeded demo match script and stable ball content key for commentary reuse."""

from __future__ import annotations

import hashlib
import json
import random
from typing import Any

from app.cricket import (
    DEMO_MATCH_ID,
    MAX_LEGAL_BALLS,
    MAX_WICKETS,
    TEAMS_BY_MATCH,
    Team,
    runs_that_rotate_strike,
)

DEMO_MATCH_SEED = 20261225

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


def pick_bowler(bowling_team: Team, last_bowler: str | None, over_num: int) -> str:
    # Rotate evenly across all 5 bowlers: max 4 overs each in T20, never consecutive.
    pool = list(bowling_team.players[6:])
    chosen = pool[(over_num - 1) % len(pool)]
    if chosen == last_bowler and len(pool) > 1:
        chosen = pool[over_num % len(pool)]
    return chosen


def delivery_content_key(ball: dict[str, Any] | Any, script_hash: str | None = None) -> str:
    """Stable SHA-256 key derived purely from ball content (excludes seq and cycle)."""

    def _g(snake: str, camel: str | None = None, default: Any = None) -> Any:
        if isinstance(ball, dict):
            if snake in ball:
                return ball[snake]
            if camel and camel in ball:
                return ball[camel]
            return default
        return getattr(ball, snake, default)

    canonical: dict[str, Any] = {
        "innings": int(_g("innings", default=1)),
        "over": int(_g("over", default=1)),
        "ball_in_over": int(_g("ball_in_over", "ballInOver", 1)),
        "striker": str(_g("striker", default="")),
        "non_striker": str(_g("non_striker", "nonStriker", "")),
        "bowler": str(_g("bowler", default="")),
        "runs_bat": int(_g("runs_bat", "runsBat", 0)),
        "extra_type": _g("extra_type", "extraType", None),
        "extra_runs": int(_g("extra_runs", "extraRuns", 0)),
        "wicket_type": _g("wicket_type", "wicketType", None),
        "player_out": _g("player_out", "playerOut", None),
        "legal": bool(_g("legal", default=True)),
    }
    if script_hash:
        canonical["script_hash"] = script_hash
    encoded = json.dumps(canonical, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _roll_delivery(
    rng: random.Random,
    innings: int,
    over: int,
    ball_in_over: int,
    striker: str,
    non_striker: str,
    bowler: str,
) -> dict[str, Any]:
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
            player_out = non_striker
        else:
            player_out = striker

    return {
        "innings": innings,
        "over": over,
        "ball_in_over": ball_in_over,
        "striker": striker,
        "non_striker": non_striker,
        "bowler": bowler,
        "runs_bat": runs_bat,
        "extra_type": extra_type,
        "extra_runs": extra_runs,
        "wicket_type": wicket_type,
        "player_out": player_out,
        "legal": legal,
    }


def _simulate_fixed_innings(
    rng: random.Random,
    innings_num: int,
    batting_team: Team,
    bowling_team: Team,
    target: int | None = None,
) -> tuple[list[dict[str, Any]], int]:
    balls: list[dict[str, Any]] = []
    striker = batting_team.players[0]
    non_striker = batting_team.players[1]
    bowler = pick_bowler(bowling_team, None, 1)
    next_batter_idx = 2
    over = 1
    legal_in_over = 0
    legal_total = 0
    runs = 0
    wickets = 0
    free_hit = False

    while wickets < MAX_WICKETS and legal_total < MAX_LEGAL_BALLS:
        if target is not None and runs >= target:
            break

        delivery = _roll_delivery(
            rng,
            innings=innings_num,
            over=over,
            ball_in_over=legal_in_over + 1,
            striker=striker,
            non_striker=non_striker,
            bowler=bowler,
        )
        # On a free hit (after a no-ball), only a run out can dismiss a batter.
        if free_hit and delivery["wicket_type"] is not None and delivery["wicket_type"] != "run_out":
            delivery["wicket_type"] = "run_out"
            delivery["player_out"] = striker
        balls.append(delivery)

        if delivery["extra_type"] == "noball":
            free_hit = True
        elif delivery["legal"]:
            free_hit = False

        runs += delivery["runs_bat"] + delivery["extra_runs"]
        if delivery["wicket_type"] is not None:
            wickets += 1
            if next_batter_idx < len(batting_team.players):
                incoming = batting_team.players[next_batter_idx]
                next_batter_idx += 1
                if delivery["player_out"] == non_striker:
                    non_striker = incoming
                else:
                    striker = incoming

        if runs_that_rotate_strike(delivery) % 2 == 1:
            striker, non_striker = non_striker, striker

        if delivery["legal"]:
            legal_total += 1
            legal_in_over += 1
            if legal_in_over >= 6:
                over += 1
                legal_in_over = 0
                striker, non_striker = non_striker, striker
                bowler = pick_bowler(bowling_team, bowler, over)

    return balls, runs


def build_demo_match_script(
    match_id: str = DEMO_MATCH_ID,
    seed: int = DEMO_MATCH_SEED,
) -> list[dict[str, Any]]:
    """Build one complete, deterministic T20 match replayed identically on every loop."""
    team_a, team_b = TEAMS_BY_MATCH[match_id]
    rng = random.Random(seed)
    inn1, inn1_runs = _simulate_fixed_innings(rng, 1, team_a, team_b, target=None)
    inn2, _ = _simulate_fixed_innings(rng, 2, team_b, team_a, target=inn1_runs + 1)
    return inn1 + inn2


def script_hash(script: tuple[dict[str, Any], ...] | list[dict[str, Any]]) -> str:
    """Stable hash of an entire match script (changes whenever any ball changes)."""
    encoded = json.dumps(list(script), sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()[:16]


DEMO_MATCH_SCRIPT: tuple[dict[str, Any], ...] = tuple(build_demo_match_script())
DEMO_SCRIPT_HASH: str = script_hash(DEMO_MATCH_SCRIPT)
