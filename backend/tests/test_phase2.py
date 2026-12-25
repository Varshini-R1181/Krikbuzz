import asyncio
import time
from pathlib import Path

import pytest
from sqlalchemy import select
from starlette.testclient import TestClient

from app.config import Settings
from app.cricket import (
    DEMO_MATCH_ID,
    TEAM_A,
    TEAM_B,
    compute_scorecard,
)
from app.main import create_app
from app.models import Ball
from app.simulator import derive_next_state
from app.ws_hub import WebSocketHub


def _ball(
    seq: int,
    *,
    cycle: int = 1,
    innings: int = 1,
    over: int = 1,
    ball_in_over: int = 1,
    striker: str = "A1",
    non_striker: str = "A2",
    bowler: str = "B1",
    runs_bat: int = 0,
    extra_type: str | None = None,
    extra_runs: int = 0,
    wicket_type: str | None = None,
    player_out: str | None = None,
    legal: bool = True,
) -> dict:
    return {
        "seq": seq,
        "match_id": DEMO_MATCH_ID,
        "cycle": cycle,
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


def _ball_obj(seq: int, **kwargs) -> Ball:
    return Ball(**_ball(seq, **kwargs))


def test_scorecard_empty():
    sc = compute_scorecard([])
    assert sc["runs"] == 0
    assert sc["wickets"] == 0
    assert sc["legalBalls"] == 0
    assert sc["overs"] == "0.0"
    assert sc["runRate"] == 0.0
    assert sc["lastSixBalls"] == []
    assert sc["status"] == "live"


def test_scorecard_extras_and_run_out_rules():
    balls = [
        # Wide at start of over: +1 team, +1 bowler, NOT legal, NOT ball faced
        _ball(1, ball_in_over=1, extra_type="wide", extra_runs=1, legal=False),
        # No-ball + 4 off bat: +5 team, +5 bowler, NOT legal, DOES count as ball faced
        _ball(2, ball_in_over=1, runs_bat=4, extra_type="noball", extra_runs=1, legal=False),
        # Bye 2: +2 team, 0 batter, 0 bowler, legal
        _ball(3, ball_in_over=1, extra_type="bye", extra_runs=2, legal=True),
        # Leg-bye 1: +1 team, 0 batter, 0 bowler, legal
        _ball(4, ball_in_over=2, extra_type="legbye", extra_runs=1, legal=True),
        # Normal 1 run: +1 team, +1 batter, +1 bowler, legal
        _ball(5, ball_in_over=3, striker="A2", non_striker="A1", runs_bat=1, legal=True),
        # Run out: team wicket +1, bowler wicket +0
        _ball(6, ball_in_over=4, wicket_type="run_out", player_out="A1", legal=True),
        # Bowled: team wicket +1, bowler wicket +1
        _ball(7, ball_in_over=5, striker="A3", wicket_type="bowled", player_out="A3", legal=True),
        # Six to finish over: legal
        _ball(8, ball_in_over=6, striker="A4", runs_bat=6, legal=True),
    ]
    sc = compute_scorecard(balls)
    inn = sc["inningsList"][0]

    assert inn["runs"] == 1 + 5 + 2 + 1 + 1 + 0 + 0 + 6
    assert inn["wickets"] == 2
    assert inn["legalBalls"] == 6
    assert inn["overs"] == "1.0"
    assert inn["runRate"] == 16.0

    batting = {b["name"]: b for b in inn["batting"]}
    # A1 faced: no-ball (1), bye (1), leg-bye (1), run-out (1) = 4 balls (wide NOT counted).
    assert batting["A1"]["runs"] == 4
    assert batting["A1"]["balls"] == 4
    assert batting["A1"]["fours"] == 1
    assert batting["A1"]["out"] is True

    # Bowler charged: wide(1) + noball+4(5) + single(1) + six(6) = 13 (byes/leg-byes excluded).
    bowler = inn["bowling"][0]
    assert bowler["runs"] == 13
    assert bowler["legalBalls"] == 6
    assert bowler["overs"] == "1.0"
    # Run out NOT credited to bowler; only bowled counts.
    assert bowler["wickets"] == 1
    assert len(inn["lastSixBalls"]) == 6


def test_strike_rotation_wide_and_end_of_over():
    # Plain wide should NOT rotate strike.
    wide_only = [_ball_obj(1, striker=TEAM_A.players[0], non_striker=TEAM_A.players[1], bowler=TEAM_B.players[6], extra_type="wide", extra_runs=1, legal=False)]
    state = derive_next_state(wide_only, 1, DEMO_MATCH_ID)
    assert state.striker == TEAM_A.players[0]
    assert state.legal_balls_in_over == 0

    # Wide + 1 extra run run (extra_runs=2) SHOULD rotate strike.
    wide_run = [_ball_obj(1, striker=TEAM_A.players[0], non_striker=TEAM_A.players[1], bowler=TEAM_B.players[6], extra_type="wide", extra_runs=2, legal=False)]
    state2 = derive_next_state(wide_run, 1, DEMO_MATCH_ID)
    assert state2.striker == TEAM_A.players[1]

    # Odd run on 6th legal ball: odd-run swap + end-of-over swap cancel out!
    over_balls = [
        _ball_obj(i, ball_in_over=i, striker=TEAM_A.players[0], non_striker=TEAM_A.players[1], bowler=TEAM_B.players[6], runs_bat=(1 if i == 6 else 0))
        for i in range(1, 7)
    ]
    state3 = derive_next_state(over_balls, 1, DEMO_MATCH_ID)
    assert state3.over == 2
    assert state3.legal_balls_in_over == 0
    assert state3.striker == TEAM_A.players[0]
    assert state3.bowler != TEAM_B.players[6]


def test_tenth_wicket_and_target_chased_mid_over():
    # 10 wickets fall inside over 2 -> innings 1 ends immediately.
    inn1_balls = [
        _ball(
            i,
            innings=1,
            over=(1 if i <= 6 else 2),
            ball_in_over=(i if i <= 6 else i - 6),
            striker=f"A{i}",
            non_striker="A11",
            runs_bat=(4 if i == 1 else 0),
            wicket_type="caught",
            player_out=f"A{i}",
        )
        for i in range(1, 11)
    ]
    sc1 = compute_scorecard(inn1_balls)
    assert sc1["status"] == "innings_break"
    assert sc1["target"] == 5
    assert sc1["overs"] == "0.0"  # innings 2 hasn't started yet
    assert sc1["inningsList"][0]["overs"] == "1.4"

    # Innings 2 chases target of 5 on ball 1 -> match complete mid-over.
    inn2_ball = _ball(11, innings=2, over=1, ball_in_over=1, striker="B1", non_striker="B2", bowler="A9", runs_bat=6)
    sc2 = compute_scorecard(inn1_balls + [inn2_ball])
    assert sc2["status"] == "complete"
    assert sc2["innings"] == 2
    assert sc2["overs"] == "0.1"
    assert "won by 10 wickets" in sc2["result"]


def test_scorecard_ignores_older_cycles():
    balls = [
        _ball(1, cycle=1, runs_bat=6),
        _ball(2, cycle=1, runs_bat=6),
        _ball(3, cycle=2, runs_bat=1),
    ]
    sc = compute_scorecard(balls)
    assert sc["cycle"] == 2
    assert sc["runs"] == 1
    assert sc["legalBalls"] == 1


async def test_matches_balls_replay_and_since_edge_cases(app, client):
    sim = app.state.simulator
    for _ in range(5):
        await sim.step()

    matches_res = await client.get("/api/matches")
    assert matches_res.status_code == 200
    matches = matches_res.json()["matches"]
    assert len(matches) == 1
    assert matches[0]["id"] == "demo"
    assert matches[0]["lastSeq"] == 5

    all_balls = await client.get("/api/matches/demo/balls?since=0")
    assert all_balls.status_code == 200
    assert [b["seq"] for b in all_balls.json()["balls"]] == [1, 2, 3, 4, 5]
    assert all(b["type"] == "ball" for b in all_balls.json()["balls"])

    after_3 = await client.get("/api/matches/demo/balls?since=3")
    assert [b["seq"] for b in after_3.json()["balls"]] == [4, 5]

    huge = await client.get("/api/matches/demo/balls?since=999999")
    assert huge.status_code == 200
    assert huge.json()["balls"] == []

    negative = await client.get("/api/matches/demo/balls?since=-10")
    assert negative.status_code == 200
    assert [b["seq"] for b in negative.json()["balls"]] == [1, 2, 3, 4, 5]

    non_numeric = await client.get("/api/matches/demo/balls?since=abc")
    assert non_numeric.status_code == 422

    unknown = await client.get("/api/matches/does-not-exist/balls?since=0")
    assert unknown.status_code == 404


async def test_server_restart_resumes_seq_and_state(tmp_path: Path):
    db_file = tmp_path / "restart.db"
    dist_dir = tmp_path / "dist"
    dist_dir.mkdir()
    settings = Settings(
        env="test",
        database_url=f"sqlite+aiosqlite:///{db_file.as_posix()}",
        jwt_secret="restart-secret-key-at-least-32-bytes",
        jwt_expire_minutes=60,
        admin_email="",
        admin_password="",
        admin_name="Admin",
        frontend_dist_dir=dist_dir,
        enable_simulator=False,
    )

    app1 = create_app(settings)
    async with app1.router.lifespan_context(app1):
        for _ in range(4):
            await app1.state.simulator.step()
        async with app1.state.session_factory() as s:
            last_before = (await s.execute(select(Ball).order_by(Ball.seq.desc()))).scalars().first()
            assert last_before is not None and last_before.seq == 4

    # Simulate a full process restart with a brand new app instance on the same DB.
    app2 = create_app(settings)
    async with app2.router.lifespan_context(app2):
        resumed_ball = await app2.state.simulator.step()
        assert resumed_ball["seq"] == 5
        assert resumed_ball["cycle"] == 1
        assert resumed_ball["innings"] == 1


async def test_cycle_rollover_prunes_older_than_12_cycles(app):
    sim = app.state.simulator
    # Seed 13 cycles rapidly so stepping into cycle 14 triggers pruning to the last 12 cycles.
    async with app.state.session_factory() as session:
        seq = 0
        for cycle in range(1, 14):
            for w in range(10):
                seq += 1
                session.add(
                    Ball(
                        seq=seq,
                        match_id=DEMO_MATCH_ID,
                        cycle=cycle,
                        innings=1,
                        over=(1 if w < 6 else 2),
                        ball_in_over=(w + 1 if w < 6 else w - 5),
                        striker=TEAM_A.players[w],
                        non_striker=TEAM_A.players[10],
                        bowler=TEAM_B.players[6],
                        runs_bat=0,
                        extra_runs=0,
                        wicket_type="bowled",
                        player_out=TEAM_A.players[w],
                        legal=True,
                    )
                )
            seq += 1
            session.add(
                Ball(
                    seq=seq,
                    match_id=DEMO_MATCH_ID,
                    cycle=cycle,
                    innings=2,
                    over=1,
                    ball_in_over=1,
                    striker=TEAM_B.players[0],
                    non_striker=TEAM_B.players[1],
                    bowler=TEAM_A.players[6],
                    runs_bat=4,
                    extra_runs=0,
                    legal=True,
                )
            )
        await session.commit()

    await sim.initialize()
    new_ball = await sim.step()
    assert new_ball["cycle"] == 14
    assert new_ball["seq"] == seq + 1

    async with app.state.session_factory() as session:
        cycles = sorted(set((await session.execute(select(Ball.cycle))).scalars().all()))
    # Only the last 12 cycles remain (3..14); cycles 1 and 2 were pruned.
    assert cycles == list(range(3, 15))


def test_stale_since_signals_truncated_rest_and_ws_resync(test_settings: Settings):
    app = create_app(test_settings)
    with TestClient(app) as client:
        async def seed_pruned_window():
            async with app.state.session_factory() as session:
                for s in (50, 51, 52):
                    session.add(
                        Ball(
                            seq=s,
                            match_id=DEMO_MATCH_ID,
                            cycle=13,
                            innings=1,
                            over=1,
                            ball_in_over=s - 49,
                            striker=TEAM_A.players[0],
                            non_striker=TEAM_A.players[1],
                            bowler=TEAM_B.players[6],
                            runs_bat=1,
                            extra_runs=0,
                            legal=True,
                        )
                    )
                await session.commit()

        client.portal.call(seed_pruned_window)

        # REST: since=10 < minRetainedSeq-1 (49) -> truncated=True.
        stale = client.get("/api/matches/demo/balls?since=10").json()
        assert stale["truncated"] is True
        assert stale["minRetainedSeq"] == 50
        assert [b["seq"] for b in stale["balls"]] == [50, 51, 52]

        # REST: since=49 (no gap before 50) -> truncated=False.
        exact = client.get("/api/matches/demo/balls?since=49").json()
        assert exact["truncated"] is False

        # WS: since=10 receives a non-ball resync notice (no seq) before retained balls.
        with client.websocket_connect("/ws?matchId=demo&since=10") as ws:
            first = ws.receive_json()
            assert first["type"] == "resync"
            assert first["minRetainedSeq"] == 50
            assert "seq" not in first
            balls = [ws.receive_json(), ws.receive_json(), ws.receive_json()]
            assert [b["seq"] for b in balls] == [50, 51, 52]


class FakeWebSocket:
    def __init__(self, delay: float = 0.0, block_forever: bool = False) -> None:
        self.sent: list[dict] = []
        self.closed = False
        self.close_code: int | None = None
        self.delay = delay
        self.block_forever = block_forever

    async def send_json(self, message: dict) -> None:
        if self.block_forever:
            await asyncio.Event().wait()
        if self.delay > 0:
            await asyncio.sleep(self.delay)
        self.sent.append(message)

    async def close(self, code: int = 1000) -> None:
        self.closed = True
        self.close_code = code


async def test_ws_hub_reconnect_during_live_burst_no_gap_no_dup():
    hub = WebSocketHub(max_queue_size=50, send_timeout_seconds=1.0)
    ws = FakeWebSocket()

    # Client reconnects with since=3.
    client = hub.register("demo", ws, since=3)

    # DB replay yields seq 4, 5, 6 while live burst broadcasts 5, 6, 7, 8 (overlap!).
    for seq in (4, 5):
        assert await hub.enqueue_replay(client, {"type": "ball", "seq": seq})
    hub.broadcast("demo", {"type": "ball", "seq": 5})
    hub.broadcast("demo", {"type": "ball", "seq": 6})
    hub.broadcast("demo", {"type": "ball", "seq": 7})
    hub.broadcast("demo", {"type": "ball", "seq": 8})
    assert await hub.enqueue_replay(client, {"type": "ball", "seq": 6})

    # Flush buffer synchronously, dropping seq <= 6.
    hub.finish_replay(client)

    # Send two more live balls after replay finishes.
    hub.broadcast("demo", {"type": "ball", "seq": 9})
    hub.broadcast("demo", {"type": "ball", "seq": 10})
    # Also send a non-ball message (commentary) to ensure it passes through without seq.
    hub.broadcast("demo", {"type": "commentary", "ballSeq": 10, "text": "Great shot!"})

    await asyncio.sleep(0.05)
    ball_seqs = [m["seq"] for m in ws.sent if m.get("type") == "ball"]
    assert ball_seqs == [4, 5, 6, 7, 8, 9, 10]
    assert any(m.get("type") == "commentary" and "seq" not in m for m in ws.sent)

    await hub.unregister(client)


async def test_ws_hub_live_broadcast_skips_ball_already_replayed_after_commit():
    """Regression test: replay finishes between DB commit and hub.broadcast()."""
    hub = WebSocketHub(max_queue_size=50, send_timeout_seconds=1.0)
    ws = FakeWebSocket()

    # Client reconnects with since=211; DB commit of seq=212 already happened,
    # so replay delivers 212 and finishes BEFORE hub.broadcast(212) fires.
    client = hub.register("demo", ws, since=211)
    assert await hub.enqueue_replay(client, {"type": "ball", "seq": 212})
    hub.finish_replay(client)
    assert client.buffering is False
    assert client.last_sent_seq == 212

    # Delayed live broadcast of seq=212 arrives now -> MUST be skipped!
    hub.broadcast("demo", {"type": "ball", "seq": 212, "sentAt": int(time.time() * 1000)})
    # Subsequent ball 213 and non-ball commentary/chat MUST still be delivered.
    hub.broadcast("demo", {"type": "commentary", "ballSeq": 212, "text": "Shot!"})
    hub.broadcast("demo", {"type": "chat", "id": 1, "text": "Nice!"})
    hub.broadcast("demo", {"type": "ball", "seq": 213, "sentAt": int(time.time() * 1000)})

    await asyncio.sleep(0.05)
    ball_seqs = [m["seq"] for m in ws.sent if m.get("type") == "ball"]
    assert ball_seqs == [212, 213]
    assert sum(1 for m in ws.sent if m.get("type") == "commentary") == 1
    assert sum(1 for m in ws.sent if m.get("type") == "chat") == 1

    await hub.unregister(client)


async def test_ws_hub_50_clients_with_one_stalled():
    hub = WebSocketHub(max_queue_size=4, send_timeout_seconds=0.15)
    healthy_sockets = [FakeWebSocket() for _ in range(49)]
    stalled_socket = FakeWebSocket(block_forever=True)

    clients = []
    for ws in healthy_sockets:
        c = hub.register("demo", ws, since=0)
        hub.finish_replay(c)
        clients.append(c)

    stalled_client = hub.register("demo", stalled_socket, since=0)
    hub.finish_replay(stalled_client)

    t0 = time.monotonic()
    for seq in range(1, 11):
        hub.broadcast("demo", {"type": "ball", "seq": seq, "sentAt": int(time.time() * 1000)})
        # Yield to the event loop so healthy sender tasks drain each delivery.
        await asyncio.sleep(0.01)
    await asyncio.sleep(0.25)
    elapsed = time.monotonic() - t0

    assert elapsed < 1.0
    for idx, ws in enumerate(healthy_sockets):
        seqs = [m["seq"] for m in ws.sent]
        assert seqs == list(range(1, 11)), f"Healthy client {idx} got {seqs}"

    assert stalled_client.closed is True
    assert stalled_socket.closed is True

    await hub.close_all()


async def test_ws_hub_queue_full_disconnects_only_slow_client():
    hub = WebSocketHub(max_queue_size=2, send_timeout_seconds=5.0)
    healthy_ws = FakeWebSocket()
    stalled_ws = FakeWebSocket(block_forever=True)

    healthy = hub.register("demo", healthy_ws, since=0)
    hub.finish_replay(healthy)
    stalled = hub.register("demo", stalled_ws, since=0)
    hub.finish_replay(stalled)

    # First let stalled_ws enter send_json and block forever.
    hub.broadcast("demo", {"type": "ball", "seq": 1})
    await asyncio.sleep(0.02)

    # Now overflow stalled's queue (size 2) while healthy drains each tick.
    for seq in (2, 3, 4, 5):
        hub.broadcast("demo", {"type": "ball", "seq": seq})
        await asyncio.sleep(0.01)

    await asyncio.sleep(0.05)
    assert stalled.closed is True
    assert healthy.closed is False
    assert [m["seq"] for m in healthy_ws.sent] == [1, 2, 3, 4, 5]
    await hub.close_all()


def test_websocket_endpoint_replay_live_and_validation(test_settings: Settings):
    app = create_app(test_settings)
    with TestClient(app) as client:
        # Unknown matchId closes with 1008.
        with pytest.raises(Exception):
            with client.websocket_connect("/ws?matchId=unknown&since=0"):
                pass

        # Non-numeric since closes with 1008.
        with pytest.raises(Exception):
            with client.websocket_connect("/ws?matchId=demo&since=abc"):
                pass

        # Deliver 3 balls before connecting.
        for _ in range(3):
            client.portal.call(app.state.simulator.step)

        with client.websocket_connect("/ws?matchId=demo&since=1") as ws:
            replayed = [ws.receive_json(), ws.receive_json()]
            assert [m["seq"] for m in replayed] == [2, 3]
            assert all(m["type"] == "ball" for m in replayed)

            # Now deliver live ball 4 and confirm it arrives over the open socket
            # (skipping any live commentary events broadcast by the Phase 6 worker).
            client.portal.call(app.state.simulator.step)
            live = ws.receive_json()
            while live.get("type") != "ball":
                assert "seq" not in live
                live = ws.receive_json()
            assert live["type"] == "ball"
            assert live["seq"] == 4
            assert isinstance(live["sentAt"], int)


async def test_simulator_schedules_from_fixed_deadline_without_adding_db_time(app):
    sim = app.state.simulator
    sim.interval_seconds = 0.25
    timestamps: list[float] = []
    done = asyncio.Event()

    async def slow_step():
        timestamps.append(time.monotonic())
        await asyncio.sleep(0.12)  # simulated DB write time
        if len(timestamps) >= 4:
            done.set()

    orig_step = sim.step
    sim.step = slow_step
    try:
        sim.start()
        await asyncio.wait_for(done.wait(), timeout=2.0)
    finally:
        await sim.stop()
        sim.step = orig_step

    gaps = [timestamps[i] - timestamps[i - 1] for i in range(1, len(timestamps))]
    # With fixed deadline, each gap is ~0.25s (NOT 0.25 + 0.12 = 0.37s).
    assert all(gap < 0.32 for gap in gaps), f"Expected fixed-deadline gaps < 0.32s, got {gaps}"
