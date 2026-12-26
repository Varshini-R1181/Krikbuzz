"""Full-match T20 cricket rules verification (rules 1-8 + free hits + loop restart + deploy safety)."""

from collections import defaultdict

from app.commentary import CommentaryWorker
from app.cricket import (
    DEMO_MATCH_ID,
    MAX_LEGAL_BALLS,
    MAX_OVERS,
    MAX_WICKETS,
    compute_scorecard,
    runs_that_rotate_strike,
)
from app.demo_match import (
    DEMO_MATCH_SCRIPT,
    build_demo_match_script,
    delivery_content_key,
    script_hash,
)
from app.simulator import MatchSimulator
from app.summaries import innings_content_key


def _assert_t20_rules(balls: list[dict]) -> None:
    sc = compute_scorecard(balls)
    assert sc["status"] == "complete"
    assert len(sc["inningsList"]) == 2

    inn1_sc, inn2_sc = sc["inningsList"]
    assert sc["target"] == inn1_sc["runs"] + 1

    # Rule 8: match result matches scores & wickets.
    if inn2_sc["runs"] >= sc["target"]:
        assert f"won by {MAX_WICKETS - inn2_sc['wickets']} wickets" in sc["result"]
    elif inn2_sc["runs"] == inn1_sc["runs"]:
        assert sc["result"] == "Match tied"
    else:
        assert f"won by {inn1_sc['runs'] - inn2_sc['runs']} runs" in sc["result"]

    for inn_num in (1, 2):
        inn_balls = [b for b in balls if b["innings"] == inn_num]
        inn_sc = sc["inningsList"][inn_num - 1]

        # Rule 1 & 4: <= 20 overs, <= 6 legal balls/over, ends cleanly.
        assert inn_sc["legalBalls"] <= MAX_LEGAL_BALLS
        assert inn_sc["wickets"] <= MAX_WICKETS
        assert inn_sc["complete"] is True
        if inn_num == 1:
            assert inn_sc["wickets"] == MAX_WICKETS or inn_sc["legalBalls"] == MAX_LEGAL_BALLS
        else:
            assert (
                inn_sc["wickets"] == MAX_WICKETS
                or inn_sc["legalBalls"] == MAX_LEGAL_BALLS
                or inn_sc["runs"] >= sc["target"]
            )

        bowler_overs: dict[str, set[int]] = defaultdict(set)
        legal_per_over: dict[int, int] = defaultdict(int)
        prev_over_bowler: str | None = None
        prev_over = 0
        dismissed: set[str] = set()
        expected_striker: str | None = None
        expected_non_striker: str | None = None
        free_hit = False
        running_runs = 0
        ended = False

        for b in inn_balls:
            assert ended is False, "Delivery bowled after innings already ended!"

            # Rule 3: wides and no-balls add >= 1 extra run and are illegal (re-bowled).
            if b["extra_type"] in ("wide", "noball"):
                assert b["extra_runs"] >= 1
                assert b["legal"] is False
            else:
                assert b["legal"] is True

            ov = b["over"]
            assert 1 <= ov <= MAX_OVERS
            if ov != prev_over:
                # Rule 2: never two consecutive overs by the same bowler.
                if prev_over_bowler is not None:
                    assert b["bowler"] != prev_over_bowler, f"Consecutive overs by {b['bowler']}"
                if prev_over > 0 and expected_striker is not None:
                    # Rule 6: strike rotates at end of over.
                    expected_striker, expected_non_striker = expected_non_striker, expected_striker
                prev_over_bowler = b["bowler"]
                prev_over = ov

            bowler_overs[b["bowler"]].add(ov)
            if b["legal"]:
                legal_per_over[ov] += 1
                assert legal_per_over[ov] <= 6

            # Rule 5: dismissed batter never bats again in that innings.
            assert b["striker"] not in dismissed
            assert b["non_striker"] not in dismissed

            # Rule 6: verify strike matches rotation from previous ball.
            if expected_striker is not None:
                assert b["striker"] == expected_striker
                assert b["non_striker"] == expected_non_striker

            # Free hit: only run_out may dismiss a batter.
            if free_hit and b["wicket_type"] is not None:
                assert b["wicket_type"] == "run_out"

            s, ns = b["striker"], b["non_striker"]
            if b["wicket_type"] is not None:
                dismissed.add(b["player_out"] or s)
                expected_striker = expected_non_striker = None
            else:
                if runs_that_rotate_strike(b) % 2 == 1:
                    s, ns = ns, s
                expected_striker, expected_non_striker = s, ns

            if b["extra_type"] == "noball":
                free_hit = True
            elif b["legal"]:
                free_hit = False

            running_runs += b["runs_bat"] + b["extra_runs"]
            if inn_num == 2 and running_runs >= sc["target"]:
                ended = True

        # Rule 2: max 4 overs per bowler per innings.
        for bowler, overs_set in bowler_overs.items():
            assert len(overs_set) <= 4, f"{bowler} bowled {len(overs_set)} overs in inn {inn_num}"


def test_scripted_demo_match_follows_all_t20_rules():
    balls = [
        {"seq": i + 1, "match_id": DEMO_MATCH_ID, "cycle": 1, **b}
        for i, b in enumerate(DEMO_MATCH_SCRIPT)
    ]
    _assert_t20_rules(balls)


async def test_loop_restart_keeps_seq_rising_and_preserves_t20_rules(app):
    sim = app.state.simulator
    full_len = len(DEMO_MATCH_SCRIPT)
    # Run through full cycle 1 + 10 balls into cycle 2.
    delivered = []
    for _ in range(full_len + 10):
        delivered.append(await sim.step())

    seqs = [b["seq"] for b in delivered]
    assert seqs == list(range(1, full_len + 11))

    cycle1 = [b for b in delivered if b["cycle"] == 1]
    cycle2_start = [b for b in delivered if b["cycle"] == 2]
    assert len(cycle1) == full_len
    assert len(cycle2_start) == 10
    # Convert camelCase WS keys for _assert_t20_rules check.
    normalized = [
        {
            "seq": b["seq"],
            "match_id": b["matchId"],
            "cycle": b["cycle"],
            "innings": b["innings"],
            "over": b["over"],
            "ball_in_over": b["ballInOver"],
            "striker": b["striker"],
            "non_striker": b["nonStriker"],
            "bowler": b["bowler"],
            "runs_bat": b["runsBat"],
            "extra_type": b["extraType"],
            "extra_runs": b["extraRuns"],
            "wicket_type": b["wicketType"],
            "player_out": b["playerOut"],
            "legal": b["legal"],
        }
        for b in cycle1
    ]
    _assert_t20_rules(normalized)

    # First 10 balls of cycle 2 match cycle 1 ball-for-ball.
    for i in range(10):
        assert delivery_content_key(cycle1[i]) == delivery_content_key(cycle2_start[i])


async def test_mid_innings_deploy_with_new_script_never_mixes_or_reuses_stale_cache(app):
    script_a = build_demo_match_script(seed=1001)
    script_b = build_demo_match_script(seed=2002)
    assert script_hash(script_a) != script_hash(script_b)

    # Deploy A plays 3 balls in cycle 1 (seq 1, 2, 3).
    sim_a = MatchSimulator(app.state.session_factory, app.state.hub, script=script_a)
    await sim_a.initialize()
    a_balls = [await sim_a.step() for _ in range(3)]
    assert [b["cycle"] for b in a_balls] == [1, 1, 1]
    assert [b["seq"] for b in a_balls] == [1, 2, 3]

    # Deploy B starts mid-innings on the same DB -> must NOT append to cycle 1.
    sim_b = MatchSimulator(app.state.session_factory, app.state.hub, script=script_b)
    await sim_b.initialize()
    first_b = await sim_b.step()
    assert first_b["cycle"] == 2
    assert first_b["innings"] == 1
    assert first_b["over"] == 1
    assert first_b["ballInOver"] == 1
    assert first_b["seq"] == 4  # seq keeps strictly increasing!
    assert delivery_content_key(first_b) == delivery_content_key(script_b[0])

    # Commentary and summary content keys differ across scripts (no stale cache reuse).
    w_a = CommentaryWorker(app.state.session_factory, app.state.hub, script=script_a)
    w_b = CommentaryWorker(app.state.session_factory, app.state.hub, script=script_b)
    assert delivery_content_key(script_a[0], w_a.script_hash) != delivery_content_key(
        script_a[0], w_b.script_hash
    )
    assert innings_content_key(script_a[:5], w_a.script_hash) != innings_content_key(
        script_a[:5], w_b.script_hash
    )
