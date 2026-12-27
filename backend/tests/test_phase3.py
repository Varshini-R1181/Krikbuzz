import asyncio
from types import SimpleNamespace

import pytest
from sqlalchemy import select

from app.cricket import DEMO_MATCH_ID, TEAM_A, TEAM_B
from app.models import Ball, Prediction
from app.predictions import (
    acquire_prediction_lock,
    calculate_points,
    get_open_prediction_window,
    runs_to_bucket,
    score_completed_overs,
)
import app.routes.predictions as prediction_routes


async def _signup_token(client, email: str, name: str) -> str:
    res = await client.post(
        "/api/auth/signup",
        json={"email": email, "password": "password123", "name": name},
    )
    assert res.status_code == 201
    return res.json()["token"]


def _delivery(
    *,
    cycle: int = 1,
    innings: int = 1,
    over: int = 1,
    ball_in_over: int = 1,
    runs_bat: int = 0,
    extra_type: str | None = None,
    extra_runs: int = 0,
    wicket_type: str | None = None,
    player_out: str | None = None,
    legal: bool = True,
) -> dict:
    return {
        "cycle": cycle,
        "innings": innings,
        "over": over,
        "ball_in_over": ball_in_over,
        "striker": TEAM_A.players[0],
        "non_striker": TEAM_A.players[1],
        "bowler": TEAM_B.players[6],
        "runs_bat": runs_bat,
        "extra_type": extra_type,
        "extra_runs": extra_runs,
        "wicket_type": wicket_type,
        "player_out": player_out,
        "legal": legal,
    }


def test_bucket_boundaries_and_scoring_matrix():
    assert runs_to_bucket(0) == "0-5"
    assert runs_to_bucket(5) == "0-5"
    assert runs_to_bucket(6) == "6-10"
    assert runs_to_bucket(10) == "6-10"
    assert runs_to_bucket(11) == "11+"
    assert runs_to_bucket(24) == "11+"

    assert calculate_points("0-5", "0-5") == 10
    assert calculate_points("6-10", "6-10") == 10
    assert calculate_points("11+", "11+") == 10

    assert calculate_points("0-5", "6-10") == 3
    assert calculate_points("6-10", "0-5") == 3
    assert calculate_points("6-10", "11+") == 3
    assert calculate_points("11+", "6-10") == 3

    assert calculate_points("0-5", "11+") == 0
    assert calculate_points("11+", "0-5") == 0


async def test_prediction_auth_validation_and_empty_leaderboard(client):
    anon = await client.post(
        "/api/matches/demo/predictions",
        json={"innings": 1, "over": 1, "bucket": "6-10"},
    )
    assert anon.status_code == 401

    token = await _signup_token(client, "val@example.com", "Validator")
    headers = {"Authorization": f"Bearer {token}"}

    bad_bucket = await client.post(
        "/api/matches/demo/predictions",
        json={"innings": 1, "over": 1, "bucket": "12-15"},
        headers=headers,
    )
    assert bad_bucket.status_code == 422

    bad_over = await client.post(
        "/api/matches/demo/predictions",
        json={"innings": 1, "over": 21, "bucket": "6-10"},
        headers=headers,
    )
    assert bad_over.status_code == 422

    far_future = await client.post(
        "/api/matches/demo/predictions",
        json={"innings": 1, "over": 5, "bucket": "6-10"},
        headers=headers,
    )
    assert far_future.status_code == 422

    lb = await client.get("/api/matches/demo/leaderboard")
    assert lb.status_code == 200
    assert lb.json() == {
        "leaderboard": [],
        "openWindow": {"cycle": 1, "innings": 1, "over": 1},
    }


async def test_two_simultaneous_predictions_exactly_one_succeeds(client):
    token = await _signup_token(client, "race@example.com", "Racer")
    headers = {"Authorization": f"Bearer {token}"}
    payload = {"innings": 1, "over": 1, "bucket": "6-10"}

    r1, r2 = await asyncio.gather(
        client.post("/api/matches/demo/predictions", json=payload, headers=headers),
        client.post("/api/matches/demo/predictions", json=payload, headers=headers),
    )
    statuses = sorted([r1.status_code, r2.status_code])
    assert statuses == [201, 409]


async def test_wide_at_start_of_over_locks_window_and_between_overs_stays_open(app, client):
    sim = app.state.simulator
    t1 = await _signup_token(client, "early@example.com", "Early")
    t2 = await _signup_token(client, "late@example.com", "Late")

    # Before ball 1 of over 1, over 1 is open.
    ok_res = await client.post(
        "/api/matches/demo/predictions",
        json={"innings": 1, "over": 1, "bucket": "6-10"},
        headers={"Authorization": f"Bearer {t1}"},
    )
    assert ok_res.status_code == 201

    # Wide at start of over 1 (illegal delivery) immediately locks over 1 and opens over 2.
    await sim.step(_delivery(over=1, ball_in_over=1, extra_type="wide", extra_runs=1, legal=False))
    locked_res = await client.post(
        "/api/matches/demo/predictions",
        json={"innings": 1, "over": 1, "bucket": "6-10"},
        headers={"Authorization": f"Bearer {t2}"},
    )
    assert locked_res.status_code == 409

    # Finish the 6 legal balls of over 1 (still no ball bowled in over 2).
    for i in range(1, 7):
        await sim.step(_delivery(over=1, ball_in_over=i, runs_bat=1, legal=True))

    # Between over 1.6 and over 2.1, over 2 MUST still be open.
    between_res = await client.post(
        "/api/matches/demo/predictions",
        json={"innings": 1, "over": 2, "bucket": "0-5"},
        headers={"Authorization": f"Bearer {t2}"},
    )
    assert between_res.status_code == 201

    # Predicting past over 1 returns 409; far future over 4 returns 422.
    past_res = await client.post(
        "/api/matches/demo/predictions",
        json={"innings": 1, "over": 1, "bucket": "0-5"},
        headers={"Authorization": f"Bearer {t2}"},
    )
    assert past_res.status_code == 409

    future_res = await client.post(
        "/api/matches/demo/predictions",
        json={"innings": 1, "over": 4, "bucket": "0-5"},
        headers={"Authorization": f"Bearer {t2}"},
    )
    assert future_res.status_code == 422

    # First delivery of over 2 locks over 2.
    await sim.step(_delivery(over=2, ball_in_over=1, runs_bat=0, legal=True))
    after_lock = await client.post(
        "/api/matches/demo/predictions",
        json={"innings": 1, "over": 2, "bucket": "6-10"},
        headers={"Authorization": f"Bearer {t1}"},
    )
    assert after_lock.status_code == 409


async def test_scoring_idempotent_and_leaderboard_ordering(app, client):
    sim = app.state.simulator
    t_exact = await _signup_token(client, "exact@example.com", "Exact")
    t_near = await _signup_token(client, "near@example.com", "Near")
    t_miss = await _signup_token(client, "miss@example.com", "Miss")

    # Predict over 1: actual will be 1+1+1+1+1+0 = 5 runs -> bucket "0-5" (boundary test).
    for token, bucket in [(t_exact, "0-5"), (t_near, "6-10"), (t_miss, "11+")]:
        res = await client.post(
            "/api/matches/demo/predictions",
            json={"innings": 1, "over": 1, "bucket": bucket},
            headers={"Authorization": f"Bearer {token}"},
        )
        assert res.status_code == 201

    for i in range(1, 7):
        await sim.step(_delivery(over=1, ball_in_over=i, runs_bat=(1 if i <= 5 else 0), legal=True))

    # Re-run scoring explicitly to prove idempotency.
    async with app.state.session_factory() as session:
        second_run = await score_completed_overs(session, DEMO_MATCH_ID, 1)
        assert second_run == 0
        await session.commit()

    lb_res = await client.get("/api/matches/demo/leaderboard")
    assert lb_res.status_code == 200
    rows = lb_res.json()["leaderboard"]
    assert [(r["name"], r["points"], r["scored"]) for r in rows] == [
        ("Exact", 10, 1),
        ("Near", 3, 1),
        ("Miss", 0, 1),
    ]


async def test_all_out_mid_over_scores_partial_over(app, client):
    sim = app.state.simulator
    token = await _signup_token(client, "allout@example.com", "AllOut")

    # Complete over 1 (6 legal dots), then predict over 2 as "0-5".
    for i in range(1, 7):
        await sim.step(_delivery(over=1, ball_in_over=i, runs_bat=0, legal=True))

    res = await client.post(
        "/api/matches/demo/predictions",
        json={"innings": 1, "over": 2, "bucket": "0-5"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert res.status_code == 201

    # 10 wickets fall across over 2? Put 9 wickets in over 1 first is simpler:
    # Here we test directly by creating a fresh cycle-1 scenario with 9 wickets in over 1? No, use DB seed.
    async with app.state.session_factory() as session:
        for w in range(1, 10):
            session.add(
                Ball(
                    seq=100 + w,
                    match_id=DEMO_MATCH_ID,
                    cycle=2,
                    innings=1,
                    over=1 if w <= 6 else 2,
                    ball_in_over=w if w <= 6 else w - 6,
                    striker=TEAM_A.players[w - 1],
                    non_striker=TEAM_A.players[10],
                    bowler=TEAM_B.players[6],
                    runs_bat=0,
                    extra_runs=0,
                    wicket_type="bowled",
                    player_out=TEAM_A.players[w - 1],
                    legal=True,
                )
            )
        await session.commit()

    # Predict cycle 2 over 3 (window after 10th wicket falls in over 2? First test over 2 mid-over 10th wicket).
    async with app.state.session_factory() as session:
        # 10th wicket falls on ball 2.4 with 4 runs already bowled in over 2 -> bucket "0-5".
        session.add(
            Ball(
                seq=110,
                match_id=DEMO_MATCH_ID,
                cycle=2,
                innings=1,
                over=2,
                ball_in_over=4,
                striker=TEAM_A.players[9],
                non_striker=TEAM_A.players[10],
                bowler=TEAM_B.players[6],
                runs_bat=4,
                extra_runs=0,
                wicket_type="run_out",
                player_out=TEAM_A.players[10],
                legal=True,
            )
        )
        # Insert prediction for cycle 2 over 2 directly.
        from app.models import User

        user = (await session.execute(select(User).where(User.email == "allout@example.com"))).scalar_one()
        session.add(
            Prediction(
                user_id=user.id,
                match_id=DEMO_MATCH_ID,
                cycle=2,
                innings=1,
                over=2,
                bucket="0-5",
                points=None,
            )
        )
        await session.flush()
        scored = await score_completed_overs(session, DEMO_MATCH_ID, 2)
        assert scored == 1
        await session.commit()

        pred = (
            await session.execute(
                select(Prediction).where(Prediction.cycle == 2, Prediction.over == 2)
            )
        ).scalar_one()
        assert pred.points == 10


async def test_loop_restart_predictions_work_and_seq_keeps_rising(app, client):
    sim = app.state.simulator
    token = await _signup_token(client, "loop@example.com", "Looper")
    headers = {"Authorization": f"Bearer {token}"}

    # Seed cycle 1 through innings 1 complete (10 wickets) and innings 2 in over 20 ball 1.
    async with app.state.session_factory() as session:
        seq = 0
        for w in range(10):
            seq += 1
            session.add(
                Ball(
                    seq=seq,
                    match_id=DEMO_MATCH_ID,
                    cycle=1,
                    innings=1,
                    over=1 if w < 6 else 2,
                    ball_in_over=w + 1 if w < 6 else w - 5,
                    striker=TEAM_A.players[w],
                    non_striker=TEAM_A.players[10],
                    bowler=TEAM_B.players[6],
                    runs_bat=10 if w == 0 else 0,
                    extra_runs=0,
                    wicket_type="bowled",
                    player_out=TEAM_A.players[w],
                    legal=True,
                )
            )
        # Innings 2: 19 overs of dots (114 legal balls) + ball 20.1 (115th legal ball).
        for i in range(115):
            seq += 1
            over = (i // 6) + 1
            ball_in_over = (i % 6) + 1
            session.add(
                Ball(
                    seq=seq,
                    match_id=DEMO_MATCH_ID,
                    cycle=1,
                    innings=2,
                    over=over,
                    ball_in_over=ball_in_over,
                    striker=TEAM_B.players[0],
                    non_striker=TEAM_B.players[1],
                    bowler=TEAM_A.players[6],
                    runs_bat=0,
                    extra_runs=0,
                    legal=True,
                )
            )
        await session.commit()

    await sim.initialize()

    # During innings 2 over 20, next cycle's innings 1 over 1 is open!
    res = await client.post(
        "/api/matches/demo/predictions",
        json={"innings": 1, "over": 1, "bucket": "6-10"},
        headers=headers,
    )
    assert res.status_code == 201
    assert res.json()["cycle"] == 2
    assert res.json()["innings"] == 1
    assert res.json()["over"] == 1

    # Finish over 20 (5 more legal balls) -> cycle 1 completes.
    for _ in range(5):
        await sim.step(_delivery(cycle=1, innings=2, over=20, ball_in_over=2, runs_bat=0, legal=True))

    # Next delivery starts cycle 2, innings 1, over 1, and seq keeps rising monotonically.
    first_c2 = await sim.step()
    assert first_c2["cycle"] == 2
    assert first_c2["innings"] == 1
    assert first_c2["over"] == 1
    assert first_c2["seq"] == seq + 6

    # Now cycle 2 over 1 is locked, and cycle 2 over 2 is open!
    res_c2_o2 = await client.post(
        "/api/matches/demo/predictions",
        json={"innings": 1, "over": 2, "bucket": "0-5"},
        headers=headers,
    )
    assert res_c2_o2.status_code == 201
    assert res_c2_o2.json()["cycle"] == 2
    assert res_c2_o2.json()["over"] == 2


async def test_prediction_races_first_delivery_atomically(app, client):
    """If simulator holds the match lock to deliver ball 1, prediction MUST wait and get 409."""
    sim = app.state.simulator
    token = await _signup_token(client, "lockrace@example.com", "LockRacer")
    headers = {"Authorization": f"Bearer {token}"}

    # Hold the simulator lock while we commit ball 1 of over 1,
    # and launch a prediction request concurrently while the lock is held.
    async with sim._lock:
        pred_task = asyncio.create_task(
            client.post(
                "/api/matches/demo/predictions",
                json={"innings": 1, "over": 1, "bucket": "6-10"},
                headers=headers,
            )
        )
        # Give pred_task a chance to run up to the lock (or finish early if not locked!).
        await asyncio.sleep(0.05)

        async with app.state.session_factory() as session:
            session.add(
                Ball(
                    seq=1,
                    match_id=DEMO_MATCH_ID,
                    cycle=1,
                    innings=1,
                    over=1,
                    ball_in_over=1,
                    striker=TEAM_A.players[0],
                    non_striker=TEAM_A.players[1],
                    bowler=TEAM_B.players[6],
                    runs_bat=0,
                    extra_runs=0,
                    legal=True,
                )
            )
            await session.commit()

    pred_res = await pred_task
    assert pred_res.status_code == 409


async def test_prediction_uses_simulator_advisory_lock_key(app, client, monkeypatch):
    token = await _signup_token(client, "pg-lock-key@example.com", "PgLockKey")
    acquired_keys = []

    async def record_lock(_db, lock_key):
        acquired_keys.append(lock_key)

    monkeypatch.setattr(prediction_routes, "acquire_prediction_lock", record_lock)
    response = await client.post(
        "/api/matches/demo/predictions",
        json={"innings": 1, "over": 1, "bucket": "0-5"},
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 201
    assert acquired_keys == [app.state.simulator._pg_lock_key]


async def test_prediction_advisory_lock_is_transaction_scoped():
    class PostgresSession:
        def __init__(self):
            self.transaction_active = True
            self.executed = []

        def get_bind(self):
            return SimpleNamespace(dialect=SimpleNamespace(name="postgresql"))

        async def execute(self, statement, parameters):
            assert self.transaction_active
            self.executed.append((str(statement), parameters))

    session = PostgresSession()
    await acquire_prediction_lock(session, 0x12345678)

    assert session.executed == [
        ("SELECT pg_advisory_xact_lock(:lock_key)", {"lock_key": 0x12345678})
    ]
