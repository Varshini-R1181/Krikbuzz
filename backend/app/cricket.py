"""Pure cricket rules and scorecard computation (SPEC section 6).

Every scorecard value is derived strictly from persisted ball records with no side effects.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

MAX_OVERS = 20
MAX_LEGAL_BALLS = MAX_OVERS * 6
MAX_WICKETS = 10


@dataclass(frozen=True)
class Team:
    code: str
    name: str
    players: tuple[str, ...]


DEMO_MATCH_ID = "demo"

TEAM_A = Team(
    code="MS",
    name="Mumbai Strikers",
    players=(
        "Aarav Sharma",
        "Kabir Mehta",
        "Rohan Nair",
        "Vikram Iyer",
        "Siddharth Rao",
        "Kunal Verma",
        "Dev Patel",
        "Nikhil Joshi",
        "Arjun Menon",
        "Pranav Kulkarni",
        "Rahul Deshmukh",
    ),
)

TEAM_B = Team(
    code="BC",
    name="Bengaluru Challengers",
    players=(
        "Ishaan Reddy",
        "Raghav Bhat",
        "Karthik Gowda",
        "Aditya Shetty",
        "Manav Kapoor",
        "Varun Krishnan",
        "Harsh Malhotra",
        "Tushar Sinha",
        "Sameer Khan",
        "Yash Gupta",
        "Deepak Rao",
    ),
)

TEAMS_BY_MATCH: dict[str, tuple[Team, Team]] = {
    DEMO_MATCH_ID: (TEAM_A, TEAM_B),
}


def format_overs(legal_balls: int) -> str:
    return f"{legal_balls // 6}.{legal_balls % 6}"


def calc_run_rate(runs: int, legal_balls: int) -> float:
    if legal_balls <= 0:
        return 0.0
    return round((runs * 6) / legal_balls, 2)


def ball_total_runs(ball: dict[str, Any] | Any) -> int:
    return int(_get(ball, "runs_bat", 0)) + int(_get(ball, "extra_runs", 0))


def ball_label(ball: dict[str, Any] | Any) -> str:
    """Short display badge for a delivery (used in last-6 strip and UI)."""
    wicket_type = _get(ball, "wicket_type")
    extra_type = _get(ball, "extra_type")
    extra_runs = int(_get(ball, "extra_runs", 0))
    runs_bat = int(_get(ball, "runs_bat", 0))

    if wicket_type:
        return "W"
    if extra_type == "wide":
        return "Wd" if extra_runs <= 1 else f"Wd+{extra_runs - 1}"
    if extra_type == "noball":
        return "Nb" if runs_bat == 0 else f"Nb+{runs_bat}"
    if extra_type == "bye":
        return f"B{extra_runs}"
    if extra_type == "legbye":
        return f"Lb{extra_runs}"
    return str(runs_bat)


def runs_that_rotate_strike(ball: dict[str, Any] | Any) -> int:
    """Number of physical runs completed by the batters (used for strike rotation)."""
    extra_type = _get(ball, "extra_type")
    extra_runs = int(_get(ball, "extra_runs", 0))
    runs_bat = int(_get(ball, "runs_bat", 0))

    if extra_type == "wide":
        # A plain wide (extra_runs == 1) has 0 physical runs; only extra runs run rotate strike.
        return max(0, extra_runs - 1)
    if extra_type == "noball":
        # No-ball penalty (1) doesn't rotate strike; bat runs do.
        return runs_bat
    if extra_type in {"bye", "legbye"}:
        return extra_runs
    return runs_bat


def _get(obj: Any, key: str, default: Any = None) -> Any:
    if isinstance(obj, dict):
        return obj.get(key, default)
    return getattr(obj, key, default)


def _compute_innings(
    innings_num: int,
    balls: list[Any],
    batting_team: Team,
    bowling_team: Team,
    target: int | None = None,
) -> dict[str, Any]:
    runs = 0
    wickets = 0
    legal_balls = 0
    extras_total = 0

    batters: dict[str, dict[str, Any]] = {}
    bowlers: dict[str, dict[str, Any]] = {}

    def ensure_batter(name: str) -> dict[str, Any]:
        if name not in batters:
            batters[name] = {
                "name": name,
                "runs": 0,
                "balls": 0,
                "fours": 0,
                "sixes": 0,
                "out": False,
                "dismissal": None,
            }
        return batters[name]

    def ensure_bowler(name: str) -> dict[str, Any]:
        if name not in bowlers:
            bowlers[name] = {
                "name": name,
                "legalBalls": 0,
                "runs": 0,
                "wickets": 0,
            }
        return bowlers[name]

    for ball in balls:
        striker = str(_get(ball, "striker"))
        non_striker = str(_get(ball, "non_striker"))
        bowler = str(_get(ball, "bowler"))
        runs_bat = int(_get(ball, "runs_bat", 0))
        extra_type = _get(ball, "extra_type")
        extra_runs = int(_get(ball, "extra_runs", 0))
        wicket_type = _get(ball, "wicket_type")
        player_out = _get(ball, "player_out")
        legal = bool(_get(ball, "legal", True))

        b_stat = ensure_batter(striker)
        ensure_batter(non_striker)
        bw_stat = ensure_bowler(bowler)

        total = runs_bat + extra_runs
        runs += total
        extras_total += extra_runs

        # Batter stats: byes/leg-byes go to team only; wide does not count as a ball faced;
        # no-ball DOES count as a ball faced (SPEC section 6).
        if extra_type != "wide":
            b_stat["balls"] += 1
        if extra_type not in {"bye", "legbye"}:
            b_stat["runs"] += runs_bat
            if runs_bat == 4:
                b_stat["fours"] += 1
            elif runs_bat == 6:
                b_stat["sixes"] += 1

        # Bowler stats: byes and leg-byes are NOT charged to the bowler.
        if extra_type not in {"bye", "legbye"}:
            bw_stat["runs"] += total
        if legal:
            legal_balls += 1
            bw_stat["legalBalls"] += 1

        # Wicket stats: run out is NOT the bowler's wicket.
        if wicket_type:
            wickets += 1
            out_name = str(player_out or striker)
            out_stat = ensure_batter(out_name)
            out_stat["out"] = True
            out_stat["dismissal"] = wicket_type.replace("_", " ")
            if wicket_type != "run_out":
                bw_stat["wickets"] += 1

    complete = (
        wickets >= MAX_WICKETS
        or legal_balls >= MAX_LEGAL_BALLS
        or (target is not None and runs >= target)
    )

    batting_list = list(batters.values())
    bowling_list = [
        {
            "name": stat["name"],
            "legalBalls": stat["legalBalls"],
            "overs": format_overs(stat["legalBalls"]),
            "runs": stat["runs"],
            "wickets": stat["wickets"],
            "economy": calc_run_rate(stat["runs"], stat["legalBalls"]),
        }
        for stat in bowlers.values()
    ]

    last_six = [ball_label(b) for b in balls[-6:]]

    return {
        "innings": innings_num,
        "battingTeam": batting_team.name,
        "battingCode": batting_team.code,
        "bowlingTeam": bowling_team.name,
        "bowlingCode": bowling_team.code,
        "runs": runs,
        "wickets": wickets,
        "legalBalls": legal_balls,
        "overs": format_overs(legal_balls),
        "runRate": calc_run_rate(runs, legal_balls),
        "extras": extras_total,
        "target": target,
        "complete": complete,
        "lastSixBalls": last_six,
        "batting": batting_list,
        "bowling": bowling_list,
    }


def compute_scorecard(
    balls: Iterable[Any],
    match_id: str = DEMO_MATCH_ID,
    cycle: int | None = None,
    teams: tuple[Team, Team] | None = None,
) -> dict[str, Any]:
    """Compute a full T20 match scorecard purely from ordered ball records.

    If `balls` spans multiple cycles and `cycle` is omitted, only the highest cycle is scored.
    """
    team_a, team_b = teams or TEAMS_BY_MATCH.get(match_id, (TEAM_A, TEAM_B))
    all_balls = sorted(list(balls), key=lambda b: int(_get(b, "seq", 0)))

    if cycle is None:
        cycle = max((int(_get(b, "cycle", 1)) for b in all_balls), default=1)

    cycle_balls = [b for b in all_balls if int(_get(b, "cycle", 1)) == cycle]
    inn1_balls = [b for b in cycle_balls if int(_get(b, "innings", 1)) == 1]
    inn2_balls = [b for b in cycle_balls if int(_get(b, "innings", 1)) == 2]

    inn1 = _compute_innings(1, inn1_balls, team_a, team_b, target=None)
    target = inn1["runs"] + 1 if inn1["complete"] else None
    inn2 = _compute_innings(2, inn2_balls, team_b, team_a, target=target)

    if inn2_balls or (inn1["complete"] and target is not None):
        current_inn = inn2
        current_balls = inn2_balls
    else:
        current_inn = inn1
        current_balls = inn1_balls

    if inn2["complete"] and target is not None:
        status = "complete"
        if inn2["runs"] >= target:
            wickets_left = MAX_WICKETS - inn2["wickets"]
            result = f"{team_b.name} won by {wickets_left} wickets"
        elif inn2["runs"] == inn1["runs"]:
            result = "Match tied"
        else:
            result = f"{team_a.name} won by {inn1['runs'] - inn2['runs']} runs"
    elif inn1["complete"] and not inn2_balls:
        status = "innings_break"
        result = None
    else:
        status = "live"
        result = None

    last_seq = int(_get(cycle_balls[-1], "seq", 0)) if cycle_balls else 0
    latest_ball = current_balls[-1] if current_balls else None

    batting_order = team_b.players if current_inn["innings"] == 2 else team_a.players
    bowling_order = team_a.players if current_inn["innings"] == 2 else team_b.players

    if latest_ball is not None:
        striker = str(_get(latest_ball, "striker"))
        non_striker = str(_get(latest_ball, "non_striker"))
        bowler = str(_get(latest_ball, "bowler"))
        over = int(_get(latest_ball, "over", 1))
        ball_in_over = int(_get(latest_ball, "ball_in_over", 0))
    else:
        striker = batting_order[0]
        non_striker = batting_order[1]
        bowler = bowling_order[-1]
        over = 1
        ball_in_over = 0

    return {
        "matchId": match_id,
        "cycle": cycle,
        "status": status,
        "result": result,
        "innings": current_inn["innings"],
        "over": over,
        "ballInOver": ball_in_over,
        "runs": current_inn["runs"],
        "wickets": current_inn["wickets"],
        "legalBalls": current_inn["legalBalls"],
        "overs": current_inn["overs"],
        "runRate": current_inn["runRate"],
        "target": target,
        "lastSixBalls": current_inn["lastSixBalls"],
        "striker": striker,
        "nonStriker": non_striker,
        "bowler": bowler,
        "battingTeam": current_inn["battingTeam"],
        "battingCode": current_inn["battingCode"],
        "bowlingTeam": current_inn["bowlingTeam"],
        "bowlingCode": current_inn["bowlingCode"],
        "lastSeq": last_seq,
        "inningsList": [inn1, inn2] if (inn2_balls or inn1["complete"]) else [inn1],
    }
