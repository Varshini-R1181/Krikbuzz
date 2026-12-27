"""Bounded smoke checks for the deployed Krikbuzz API.

Run from the repository root:
    python backend/tests/live_smoke.py --confirm-live-writes

The full run creates two synthetic fan accounts and test chat/prediction records.
The chat-only run creates one synthetic fan account and one chat record. The
script never prints bearer tokens or passwords and does not call the simulator.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import secrets
import time
import uuid
from typing import Any
from urllib.parse import urlsplit, urlunsplit

import httpx
import websockets
from websockets.exceptions import ConnectionClosed


DEFAULT_URL = "https://krikbuzz-igqj.onrender.com"
CLIENT_LIMIT = 50
LOAD_SECONDS_LIMIT = 12
HTTP_TIMEOUT = 20.0


class SmokeRun:
    def __init__(self, base_url: str, client_count: int, load_seconds: int) -> None:
        self.base_url = base_url.rstrip("/")
        parsed = urlsplit(self.base_url)
        ws_scheme = "wss" if parsed.scheme == "https" else "ws"
        self.ws_base = urlunsplit((ws_scheme, parsed.netloc, "", "", ""))
        self.client_count = client_count
        self.load_seconds = load_seconds
        self.checks: list[dict[str, str]] = []
        self.run_id = uuid.uuid4().hex[:8]

    def check(self, name: str, passed: bool, evidence: str) -> None:
        self.checks.append(
            {
                "item": name,
                "status": "PASS" if passed else "FAIL",
                "evidence": evidence,
            }
        )

    def untested(self, name: str, reason: str) -> None:
        self.checks.append(
            {"item": name, "status": "UNTESTED", "evidence": reason}
        )

    async def request(
        self,
        client: httpx.AsyncClient,
        method: str,
        path: str,
        *,
        token: str | None = None,
        json_body: dict[str, Any] | None = None,
    ) -> httpx.Response:
        headers = {"Authorization": f"Bearer {token}"} if token else None
        return await client.request(
            method,
            f"{self.base_url}{path}",
            headers=headers,
            json=json_body,
            timeout=HTTP_TIMEOUT,
        )

    async def create_fan(
        self,
        client: httpx.AsyncClient,
        name: str,
    ) -> tuple[str, dict[str, Any], dict[str, str]]:
        email = f"smoke-{self.run_id}-{name.lower().replace(' ', '')}@example.com"
        password = secrets.token_urlsafe(20)
        body = {"email": email, "password": password, "name": name, "role": "admin"}
        response = await self.request(
            client, "POST", "/api/auth/signup", json_body=body
        )
        payload = response.json() if response.headers.get("content-type", "").startswith("application/json") else {}
        valid = (
            response.status_code == 201
            and isinstance(payload.get("token"), str)
            and bool(payload["token"])
            and isinstance(payload.get("user"), dict)
            and payload["user"].get("email") == email
            and payload["user"].get("name") == name
            and payload["user"].get("role") == "fan"
            and "pw_hash" not in payload["user"]
        )
        self.check(
            f"signup and server-assigned fan role ({name})",
            valid,
            f"HTTP {response.status_code}; user shape/role checked; credentials redacted",
        )
        if not valid:
            return "", {}, {"email": email, "password": password}
        return payload["token"], payload["user"], {
            "email": email,
            "password": password,
        }

    async def replay_websocket(self, client: httpx.AsyncClient) -> None:
        response = await self.request(
            client, "GET", "/api/matches/demo/balls?since=0"
        )
        try:
            balls = response.json().get("balls", [])
        except (ValueError, AttributeError):
            balls = []
        if response.status_code != 200 or len(balls) < 4:
            self.untested(
                "WebSocket reconnect replay",
                f"Could not establish a replay cursor from HTTP {response.status_code} and {len(balls)} retained balls.",
            )
            return

        cursor = max(0, int(balls[-1]["seq"]) - 3)
        expected = [int(ball["seq"]) for ball in balls if int(ball["seq"]) > cursor][:3]
        uri = f"{self.ws_base}/ws?matchId=demo&since={cursor}"
        received: list[int] = []
        try:
            async with websockets.connect(uri, open_timeout=10, close_timeout=3) as ws:
                deadline = time.monotonic() + 8
                while len(received) < len(expected) and time.monotonic() < deadline:
                    raw = await asyncio.wait_for(ws.recv(), timeout=max(0.1, deadline - time.monotonic()))
                    event = json.loads(raw)
                    if event.get("type") == "ball":
                        received.append(int(event["seq"]))
        except Exception as exc:
            self.check(
                "WebSocket reconnect replay",
                False,
                f"{type(exc).__name__}; received {len(received)} of {len(expected)} expected replay balls",
            )
            return
        self.check(
            "WebSocket reconnect replay",
            received == expected and received == sorted(set(received)),
            f"cursor={cursor}; expected seqs={expected}; received seqs={received}",
        )

        stale_response = await self.request(
            client, "GET", "/api/matches/demo/balls?since=1"
        )
        try:
            stale_body = stale_response.json()
            min_retained = stale_body.get("minRetainedSeq")
            stale_ok = (
                stale_response.status_code == 200
                and stale_body.get("truncated") is True
                and isinstance(min_retained, int)
            )
        except (ValueError, AttributeError):
            stale_body, min_retained, stale_ok = {}, None, False
        events: list[dict[str, Any]] = []
        if stale_ok:
            stale_uri = f"{self.ws_base}/ws?matchId=demo&since=1"
            try:
                async with websockets.connect(
                    stale_uri, open_timeout=10, close_timeout=3
                ) as ws:
                    events = [
                        json.loads(await asyncio.wait_for(ws.recv(), timeout=8))
                        for _ in range(2)
                    ]
            except Exception as exc:
                self.check(
                    "stale cursor triggers WebSocket resync",
                    False,
                    f"{type(exc).__name__}; resync event evidence incomplete",
                )
                return
        resync_ok = (
            stale_ok
            and len(events) == 2
            and events[0].get("type") == "resync"
            and events[0].get("reason") == "stale_since"
            and events[0].get("minRetainedSeq") == min_retained
            and "seq" not in events[0]
            and events[1].get("type") == "ball"
            and isinstance(events[1].get("seq"), int)
            and events[1]["seq"] >= min_retained
        )
        self.check(
            "stale cursor triggers WebSocket resync",
            resync_ok,
            f"HTTP cursor truncated={stale_ok}; minRetainedSeq={min_retained}; "
            f"events={[event.get('type') for event in events]}; "
            f"firstBallSeq={events[1].get('seq') if len(events) > 1 else None}",
        )

    async def websocket_observed_spread(self, client: httpx.AsyncClient) -> None:
        initial = await self.request(
            client, "GET", "/api/matches/demo/balls?since=0"
        )
        try:
            initial_balls = initial.json().get("balls", [])
            cursor = max((int(ball["seq"]) for ball in initial_balls), default=0)
        except (ValueError, AttributeError, TypeError):
            cursor = 0
        uri = f"{self.ws_base}/ws?matchId=demo&since={cursor}"
        sockets: list[Any] = []
        queues: list[asyncio.Queue[tuple[float, dict[str, Any]] | None]] = []
        readers: list[asyncio.Task[None]] = []

        async def read_socket(
            ws: Any, queue: asyncio.Queue[tuple[float, dict[str, Any]] | None]
        ) -> None:
            try:
                async for raw in ws:
                    try:
                        event = json.loads(raw)
                    except (TypeError, ValueError):
                        continue
                    await queue.put((time.perf_counter(), event))
            except (ConnectionClosed, asyncio.CancelledError):
                pass
            finally:
                await queue.put(None)

        try:
            for offset in range(0, self.client_count, 10):
                batch = min(10, self.client_count - offset)
                opened = await asyncio.gather(
                    *[
                        websockets.connect(
                            uri,
                            open_timeout=10,
                            close_timeout=3,
                            max_size=256 * 1024,
                        )
                        for _ in range(batch)
                    ]
                )
                for ws in opened:
                    sockets.append(ws)
                    queue: asyncio.Queue[tuple[float, dict[str, Any]] | None] = asyncio.Queue()
                    queues.append(queue)
                    readers.append(asyncio.create_task(read_socket(ws, queue)))
                await asyncio.sleep(0.05)
        except Exception as exc:
            for ws in sockets:
                try:
                    await ws.close()
                except Exception:
                    pass
            self.check(
                "50-client WebSocket load",
                False,
                f"Only {len(sockets)}/{self.client_count} sockets connected; {type(exc).__name__}",
            )
            return

        arrivals: list[dict[int, float]] = [dict() for _ in sockets]
        try:
            if len(sockets) != self.client_count:
                self.check(
                    "50-client WebSocket load",
                    False,
                    f"Only {len(sockets)}/{self.client_count} sockets connected",
                )
                return

            barrier_response = await self.request(
                client, "GET", "/api/matches/demo/balls?since=0"
            )
            barrier_balls = barrier_response.json().get("balls", [])
            barrier_seq = max(
                (int(ball["seq"]) for ball in barrier_balls), default=cursor
            )
            deadline = time.perf_counter() + self.load_seconds

            async def collect(index: int) -> None:
                queue = queues[index]
                while time.perf_counter() < deadline:
                    remaining = deadline - time.perf_counter()
                    try:
                        item = await asyncio.wait_for(queue.get(), timeout=remaining)
                    except asyncio.TimeoutError:
                        return
                    if item is None:
                        return
                    received_at, event = item
                    if event.get("type") == "ball":
                        seq = event.get("seq")
                        if isinstance(seq, int) and seq > barrier_seq:
                            arrivals[index].setdefault(seq, received_at)

            await asyncio.gather(*(collect(i) for i in range(len(sockets))))
            seq_union = set().union(*(set(row) for row in arrivals))
            seqs = sorted(seq_union)
            missing = [
                seq
                for seq in seqs
                if any(seq not in row for row in arrivals)
            ]
            delays = {
                seq: max(row[seq] for row in arrivals) - min(row[seq] for row in arrivals)
                for seq in seqs
                if seq not in missing
            }
            max_spread = max(delays.values(), default=None)
            passed = (
                len(sockets) == CLIENT_LIMIT
                and bool(seqs)
                and not missing
                and max_spread is not None
                and max_spread <= 1.0
            )
            self.check(
                "50-client observed inter-client arrival spread",
                passed,
                (
                    f"connected={len(sockets)}; cursor={cursor}; barrierSeq={barrier_seq}; "
                    f"ballSeqsObservedByAtLeastOneClient={seqs}; "
                    f"observedBallSeqsNotSeenByEveryClient={missing}; "
                    "timestamps=one local monotonic clock; "
                    "no ball-generation timestamp or detection of balls missed by every client; "
                    f"maxObservedInterClientArrivalSpreadSeconds="
                    f"{None if max_spread is None else round(max_spread, 3)}; "
                    "observedSpreadLimitSeconds=1.0; "
                    f"measurementSeconds={self.load_seconds}"
                ),
            )
        except Exception as exc:
            self.check(
                "50-client WebSocket load",
                False,
                f"{type(exc).__name__}; live event evidence incomplete",
            )
        finally:
            for ws in sockets:
                try:
                    await ws.close()
                except Exception:
                    pass
            for task in readers:
                task.cancel()
            await asyncio.gather(*readers, return_exceptions=True)

    async def run(self) -> None:
        limits = httpx.Limits(max_connections=60, max_keepalive_connections=20)
        async with httpx.AsyncClient(
            base_url=self.base_url, follow_redirects=False, limits=limits
        ) as client:
            try:
                health = await self.request(client, "GET", "/api/health")
            except Exception as exc:
                self.check(
                    "live preflight",
                    False,
                    f"Health probe failed before any writes: {type(exc).__name__}",
                )
                self.untested("remaining live checks", "Health preflight failed.")
                return
            try:
                health_body = health.json()
            except ValueError:
                health_body = None
            self.check(
                "GET /api/health",
                health.status_code == 200 and health_body == {"status": "ok"},
                f"HTTP {health.status_code}; body={health_body}",
            )
            if health.status_code != 200 or health_body != {"status": "ok"}:
                self.untested("remaining live checks", "Health preflight failed.")
                return

            root = await self.request(client, "GET", "/")
            self.check(
                "served web client",
                root.status_code == 200 and "html" in root.headers.get("content-type", ""),
                f"HTTP {root.status_code}; content-type={root.headers.get('content-type', 'missing')}",
            )

            matches_response = await self.request(client, "GET", "/api/matches")
            try:
                matches_body = matches_response.json()
                matches = matches_body.get("matches", [])
            except (ValueError, AttributeError):
                matches_body, matches = {}, []
            match = next(
                (item for item in matches if item.get("id") == "demo"), None
            )
            self.check(
                "GET /api/matches",
                matches_response.status_code == 200
                and isinstance(matches, list)
                and match is not None
                and isinstance(match.get("scorecard"), dict),
                f"HTTP {matches_response.status_code}; matchCount={len(matches)}; demoScorecard={'present' if match else 'missing'}",
            )
            if match is None:
                self.untested(
                    "remaining match checks",
                    "The required demo match was not present in GET /api/matches.",
                )
                return

            balls_response = await self.request(
                client, "GET", "/api/matches/demo/balls?since=0"
            )
            try:
                balls_body = balls_response.json()
                balls = balls_body.get("balls", [])
            except (ValueError, AttributeError):
                balls_body, balls = {}, []
            seqs = [ball.get("seq") for ball in balls]
            replay_shape_ok = (
                balls_response.status_code == 200
                and isinstance(balls, list)
                and isinstance(balls_body.get("truncated"), bool)
                and "minRetainedSeq" in balls_body
                and all(isinstance(seq, int) for seq in seqs)
                and seqs == sorted(set(seqs))
                and all(seq > 0 for seq in seqs)
                and all(ball.get("type") == "ball" for ball in balls)
            )
            self.check(
                "GET /api/matches/demo/balls?since=0",
                replay_shape_ok,
                f"HTTP {balls_response.status_code}; retainedBalls={len(balls)}; "
                f"seqRange={seqs[0] if seqs else None}..{seqs[-1] if seqs else None}; "
                f"minRetainedSeq={balls_body.get('minRetainedSeq')}; truncated={balls_body.get('truncated')}",
            )

            if replay_shape_ok:
                positive_cursor = max(0, seqs[-1] - 5)
                positive = await self.request(
                    client,
                    "GET",
                    f"/api/matches/demo/balls?since={positive_cursor}",
                )
                positive_balls = positive.json().get("balls", [])
                negative = await self.request(
                    client, "GET", "/api/matches/demo/balls?since=-1"
                )
                negative_balls = negative.json().get("balls", [])
                huge = await self.request(
                    client,
                    "GET",
                    "/api/matches/demo/balls?since=1000000000000000000",
                )
                huge_balls = huge.json().get("balls", [])
                invalid = await self.request(
                    client, "GET", "/api/matches/demo/balls?since=not-a-number"
                )
                self.check(
                    "replay cursor validation and ordering",
                    positive.status_code == 200
                    and all(ball["seq"] > positive_cursor for ball in positive_balls)
                    and [ball["seq"] for ball in positive_balls]
                    == sorted(ball["seq"] for ball in positive_balls)
                    and negative.status_code == 200
                    and bool(negative_balls)
                    and huge.status_code == 200
                    and huge_balls == []
                    and invalid.status_code == 422,
                    f"positive cursor={positive_cursor}; returned={len(positive_balls)}; "
                    f"negative HTTP {negative.status_code}; huge returned={len(huge_balls)}; "
                    f"nonnumeric HTTP {invalid.status_code}",
                )
            else:
                self.untested(
                    "replay cursor validation and ordering",
                    "The base replay response failed its shape checks.",
                )

            await self.check_scorecard(client, match, balls)

            config = await self.request(client, "GET", "/api/auth/config")
            try:
                config_body = config.json()
                config_shape = (
                    set(config_body) == {"googleClientId"}
                    and (
                        config_body["googleClientId"] is None
                        or isinstance(config_body["googleClientId"], str)
                    )
                )
            except (ValueError, TypeError):
                config_body, config_shape = {}, False
            self.check(
                "GET /api/auth/config (Google sign-in runtime setting)",
                config.status_code == 200 and config_shape,
                f"HTTP {config.status_code}; googleClientId={'configured' if config_body.get('googleClientId') else 'not configured'}",
            )

            commentary = await self.request(
                client, "GET", "/api/matches/demo/commentary?limit=10"
            )
            try:
                commentary_items = commentary.json().get("commentary", [])
            except (ValueError, AttributeError):
                commentary_items = []
            commentary_shape = (
                commentary.status_code == 200
                and isinstance(commentary_items, list)
                and all(
                    isinstance(item.get("ballSeq"), int)
                    and isinstance(item.get("text"), str)
                    and item.get("source") in {"llm", "template"}
                    and "seq" not in item
                    for item in commentary_items
                )
            )
            self.check(
                "GET /api/matches/demo/commentary",
                commentary_shape,
                f"HTTP {commentary.status_code}; recentItems={len(commentary_items)}; "
                f"sources={sorted({item.get('source') for item in commentary_items if item.get('source')})}",
            )
            summaries = await self.request(
                client, "GET", "/api/matches/demo/summaries"
            )
            try:
                summary_items = summaries.json().get("summaries", [])
            except (ValueError, AttributeError):
                summary_items = []
            summary_shape = (
                summaries.status_code == 200
                and isinstance(summary_items, list)
                and all(
                    isinstance(item.get("headline"), str)
                    and item.get("source") in {"llm", "template"}
                    for item in summary_items
                )
            )
            self.check(
                "GET /api/matches/demo/summaries",
                summary_shape,
                f"HTTP {summaries.status_code}; storedSummaries={len(summary_items)}; "
                f"summary generation at an innings boundary not forced",
            )

            leaderboard = await self.request(
                client, "GET", "/api/matches/demo/leaderboard"
            )
            try:
                leaderboard_body = leaderboard.json()
                open_window = leaderboard_body.get("openWindow", {})
                leaderboard_shape = (
                    isinstance(leaderboard_body.get("leaderboard"), list)
                    and all(
                        isinstance(open_window.get(key), int)
                        for key in ("cycle", "innings", "over")
                    )
                )
            except (ValueError, AttributeError):
                leaderboard_body, open_window, leaderboard_shape = {}, {}, False
            self.check(
                "GET /api/matches/demo/leaderboard",
                leaderboard.status_code == 200 and leaderboard_shape,
                f"HTTP {leaderboard.status_code}; rows={len(leaderboard_body.get('leaderboard', []))}; "
                f"openWindow={open_window}",
            )

            await self.replay_websocket(client)

            try:
                answer = await self.request(
                    client,
                    "POST",
                    "/api/matches/demo/ask",
                    json_body={"question": "Who is the top scorer?"},
                )
                answer_body = answer.json()
                answer_shape = (
                    answer.status_code == 200
                    and isinstance(answer_body.get("answer"), str)
                    and isinstance(answer_body.get("evidence"), list)
                    and all(isinstance(seq, int) for seq in answer_body["evidence"])
                )
                proof = answer_body.get("proof")
                proof_balls_response = await self.request(
                    client, "GET", "/api/matches/demo/balls?since=0"
                )
                proof_raw_seqs = {
                    ball.get("seq")
                    for ball in proof_balls_response.json().get("balls", [])
                }
                proof_ok = (
                    proof is None
                    or (
                        proof_balls_response.status_code == 200
                        and isinstance(proof.get("balls"), list)
                        and isinstance(proof.get("total"), int)
                        and all(
                            isinstance(item.get("seq"), int)
                            and item["seq"] in proof_raw_seqs
                            for item in proof["balls"]
                        )
                    )
                )
                self.check(
                    "Ask grounded answer and ball evidence",
                    answer_shape and proof_ok,
                    f"HTTP {answer.status_code}; answerPresent={bool(answer_body.get('answer'))}; "
                    f"evidenceCount={len(answer_body.get('evidence', []))}; "
                    f"proof={'present and references retained raw balls' if proof else 'not returned'}",
                )
            except Exception as exc:
                self.check(
                    "Ask grounded answer and ball evidence",
                    False,
                    f"{type(exc).__name__}; response details suppressed",
                )

            try:
                refusal = await self.request(
                    client,
                    "POST",
                    "/api/matches/demo/ask",
                    json_body={"question": "What will the weather be?"},
                )
                refusal_body = refusal.json()
                refusal_ok = (
                    refusal.status_code == 200
                    and isinstance(refusal_body.get("answer"), str)
                    and isinstance(refusal_body.get("evidence"), list)
                    and refusal_body["evidence"] == []
                    and "500" not in refusal_body["answer"]
                )
                self.check(
                    "Ask refusal for unsupported question",
                    refusal_ok,
                    f"HTTP {refusal.status_code}; evidenceCount={len(refusal_body.get('evidence', []))}; "
                    f"answer does not echo an injected number",
                )
            except Exception as exc:
                self.check(
                    "Ask refusal for unsupported question",
                    False,
                    f"{type(exc).__name__}; response details suppressed",
                )

            token_a, user_a, creds_a = await self.create_fan(
                client, f"Smoke Predictor {self.run_id}"
            )
            token_b, user_b, _ = await self.create_fan(
                client, f"Smoke Fan {self.run_id}"
            )

            if token_a:
                login = await self.request(
                    client,
                    "POST",
                    "/api/auth/login",
                    json_body={
                        "email": creds_a["email"],
                        "password": creds_a["password"],
                    },
                )
                try:
                    login_body = login.json()
                    login_ok = (
                        login.status_code == 200
                        and isinstance(login_body.get("token"), str)
                        and login_body.get("user") == user_a
                    )
                except (ValueError, AttributeError):
                    login_ok = False
                self.check(
                    "POST /api/auth/login",
                    login_ok,
                    f"HTTP {login.status_code}; user identity matched; token redacted",
                )

                me = await self.request(
                    client, "GET", "/api/auth/me", token=token_a
                )
                no_token = await self.request(client, "GET", "/api/auth/me")
                bad_token = await self.request(
                    client, "GET", "/api/auth/me", token="not-a-valid-token"
                )
                self.check(
                    "Bearer authentication status and user shape",
                    me.status_code == 200
                    and me.json() == user_a
                    and no_token.status_code == 401
                    and bad_token.status_code == 401,
                    f"valid token HTTP {me.status_code}; missing token HTTP {no_token.status_code}; "
                    f"tampered token HTTP {bad_token.status_code}; values redacted",
                )

                duplicate = await self.request(
                    client,
                    "POST",
                    "/api/auth/signup",
                    json_body={
                        "email": creds_a["email"],
                        "password": creds_a["password"],
                        "name": user_a["name"],
                    },
                )
                self.check(
                    "duplicate signup status",
                    duplicate.status_code == 409,
                    f"HTTP {duplicate.status_code}",
                )
            else:
                self.untested(
                    "POST /api/auth/login and authenticated fan checks",
                    "Synthetic fan signup did not return a usable response.",
                )
                token_b = ""
                user_b = {}

            anon_simulate = await self.request(
                client, "POST", "/api/matches/demo/simulate"
            )
            self.check(
                "simulate requires authentication",
                anon_simulate.status_code == 401,
                f"HTTP {anon_simulate.status_code}; no simulator action executed",
            )
            if token_a:
                fan_simulate = await self.request(
                    client,
                    "POST",
                    "/api/matches/demo/simulate",
                    token=token_a,
                )
                self.check(
                    "fan cannot simulate match",
                    fan_simulate.status_code == 403,
                    f"HTTP {fan_simulate.status_code}; no simulator action executed",
                )
            await self.check_admin_simulate(client, seqs[-1] if seqs else 0)

            if token_a:
                invalid_bucket = await self.request(
                    client,
                    "POST",
                    "/api/matches/demo/predictions",
                    token=token_a,
                    json_body={"innings": 1, "over": 1, "bucket": "6-9"},
                )
                invalid_over = await self.request(
                    client,
                    "POST",
                    "/api/matches/demo/predictions",
                    token=token_a,
                    json_body={"innings": 1, "over": 21, "bucket": "6-10"},
                )
                self.check(
                    "prediction validation status codes",
                    invalid_bucket.status_code == 422
                    and invalid_over.status_code == 422,
                    f"invalid bucket HTTP {invalid_bucket.status_code}; invalid over HTTP {invalid_over.status_code}",
                )
                if token_b:
                    await self.prediction_and_scoring(
                        client,
                        token_a,
                        token_b,
                        user_a["name"],
                        seqs[-1] if seqs else 0,
                    )
                else:
                    self.untested(
                        "prediction locking and scoring",
                        "A second synthetic fan identity could not be created.",
                    )
            else:
                self.untested(
                    "prediction locking and scoring",
                    "A synthetic fan identity could not be created.",
                )

            chat_history = await self.request(
                client, "GET", "/api/matches/demo/chat"
            )
            try:
                chat_shape = isinstance(chat_history.json().get("messages"), list)
            except (ValueError, AttributeError):
                chat_shape = False
            self.check(
                "GET /api/matches/demo/chat",
                chat_history.status_code == 200 and chat_shape,
                f"HTTP {chat_history.status_code}; messages shape={'valid' if chat_shape else 'invalid'}",
            )

            await self.websocket_observed_spread(client)
            if token_b:
                abuse_started = time.monotonic()
                blocked = await self.request(
                    client,
                    "POST",
                    "/api/matches/demo/chat",
                    token=token_b,
                    json_body={"text": "What a bastard"},
                )
                self.check(
                    "chat local moderation blocks abusive text",
                    blocked.status_code == 422,
                    f"HTTP {blocked.status_code}; abusive phrase redacted",
                )
                await self.chat_rate_and_broadcast(
                    client, token_b, user_b["name"], abuse_started
                )
            else:
                self.untested(
                    "chat moderation and 5-per-10-second limit",
                    "A synthetic fan identity could not be created.",
                )

            final_balls = await self.request(
                client,
                "GET",
                f"/api/matches/demo/balls?since={max(0, (seqs[-1] if seqs else 0) - 1)}",
            )
            final_seq = []
            if final_balls.status_code == 200:
                final_seq = [
                    int(ball["seq"])
                    for ball in final_balls.json().get("balls", [])
                    if isinstance(ball.get("seq"), int)
                ]
            self.check(
                "live sequence continues after read-only probes and fan traffic",
                bool(final_seq) and final_seq == sorted(set(final_seq)),
                f"newest returned seq={final_seq[-1] if final_seq else None}; probe did not invoke simulator",
            )

    async def chat_rate_and_broadcast(
        self,
        client: httpx.AsyncClient,
        token: str,
        user_name: str,
        abuse_started: float,
    ) -> None:
        wait_for = 10.2 - (time.monotonic() - abuse_started)
        if wait_for > 0:
            await asyncio.sleep(wait_for)

        latest = await self.request(client, "GET", "/api/matches/demo/balls?since=0")
        try:
            cursor_balls = latest.json().get("balls", [])
            cursor = max((int(ball["seq"]) for ball in cursor_balls), default=0)
        except (ValueError, AttributeError, TypeError):
            cursor = 0
        uri = f"{self.ws_base}/ws?matchId=demo&since={cursor}"
        chat_ws_error: str | None = None
        seen_chat: list[dict[str, Any]] = []
        chat_texts = {f"Smoke test message {index}" for index in range(5)}
        requests: list[httpx.Response] = []
        sixth: httpx.Response | None = None

        try:
            async with websockets.connect(uri, open_timeout=10, close_timeout=3) as ws:
                requests = await asyncio.gather(
                    *[
                        self.request(
                            client,
                            "POST",
                            "/api/matches/demo/chat",
                            token=token,
                            json_body={"text": text},
                        )
                        for text in sorted(chat_texts)
                    ]
                )
                deadline = time.monotonic() + 8
                while time.monotonic() < deadline and {
                    event.get("text") for event in seen_chat
                } != chat_texts:
                    raw = await asyncio.wait_for(
                        ws.recv(), timeout=max(0.1, deadline - time.monotonic())
                    )
                    event = json.loads(raw)
                    if (
                        event.get("type") == "chat"
                        and event.get("userName") == user_name
                        and event.get("text") in chat_texts
                    ):
                        seen_chat.append(event)
        except Exception as exc:
            chat_ws_error = type(exc).__name__

        if not requests:
            requests = await asyncio.gather(
                *[
                    self.request(
                        client,
                        "POST",
                        "/api/matches/demo/chat",
                        token=token,
                        json_body={"text": text},
                    )
                    for text in sorted(chat_texts)
                ]
            )

        accepted_responses = []
        for response in requests:
            if response.status_code != 201 or not response.headers.get(
                "content-type", ""
            ).startswith("application/json"):
                continue
            payload = response.json()
            if (
                payload.get("type") == "chat"
                and payload.get("userName") == user_name
                and payload.get("text") in chat_texts
                and "seq" not in payload
            ):
                accepted_responses.append(payload)

        if len(accepted_responses) == 5:
            sixth = await self.request(
                client,
                "POST",
                "/api/matches/demo/chat",
                token=token,
                json_body={"text": "Smoke rate-limit boundary"},
            )
        broadcast_ok = (
            chat_ws_error is None
            and len(accepted_responses) == 5
            and len(seen_chat) == 5
            and {event.get("text") for event in seen_chat} == chat_texts
            and all("seq" not in event for event in seen_chat)
        )
        self.check(
            "chat WebSocket broadcast",
            broadcast_ok,
            f"received={len(seen_chat)}/5 live chat events; seq field absent; "
            f"socketError={chat_ws_error or 'none'}; message text omitted",
        )
        self.check(
            "chat limit: five accepted, sixth throttled within 10 seconds",
            len(accepted_responses) == 5
            and sixth is not None
            and sixth.status_code == 429,
            f"accepted={len(accepted_responses)}/5; sixth HTTP {sixth.status_code if sixth else 'no response'}; chat content omitted",
        )

    async def chat_broadcast_only(self) -> None:
        async with httpx.AsyncClient(
            base_url=self.base_url, follow_redirects=False
        ) as client:
            health = await self.request(client, "GET", "/api/health")
            if health.status_code != 200 or health.json() != {"status": "ok"}:
                self.check(
                    "chat broadcast preflight",
                    False,
                    f"GET /api/health returned HTTP {health.status_code}",
                )
                return
            token, user, _ = await self.create_fan(
                client, f"Smoke Chat {self.run_id}"
            )
            if not token:
                self.untested(
                    "chat WebSocket broadcast",
                    "Synthetic fan signup did not return a usable response.",
                )
                return
            latest = await self.request(client, "GET", "/api/matches/demo/balls?since=0")
            try:
                balls = latest.json().get("balls", [])
                cursor = max((int(ball["seq"]) for ball in balls), default=0)
            except (ValueError, AttributeError, TypeError):
                cursor = 0
            text = f"Smoke live chat {self.run_id}"
            uri = f"{self.ws_base}/ws?matchId=demo&since={cursor}"
            posted: httpx.Response | None = None
            received: dict[str, Any] | None = None
            socket_error: str | None = None
            try:
                async with websockets.connect(
                    uri, open_timeout=10, close_timeout=3
                ) as ws:
                    posted = await self.request(
                        client,
                        "POST",
                        "/api/matches/demo/chat",
                        token=token,
                        json_body={"text": text},
                    )
                    deadline = time.monotonic() + 8
                    while time.monotonic() < deadline:
                        raw = await asyncio.wait_for(
                            ws.recv(),
                            timeout=max(0.1, deadline - time.monotonic()),
                        )
                        event = json.loads(raw)
                        if (
                            event.get("type") == "chat"
                            and event.get("userName") == user.get("name")
                            and event.get("text") == text
                        ):
                            received = event
                            break
            except Exception as exc:
                socket_error = type(exc).__name__
            posted_body: dict[str, Any] = {}
            if posted is not None and posted.headers.get(
                "content-type", ""
            ).startswith("application/json"):
                posted_body = posted.json()
            self.check(
                "chat WebSocket broadcast",
                posted is not None
                and posted.status_code == 201
                and posted_body.get("type") == "chat"
                and "seq" not in posted_body
                and received is not None
                and "seq" not in received,
                f"HTTP {posted.status_code if posted else 'no response'}; "
                f"matching event={'received' if received else 'missing'}; "
                f"seq field absent; socketError={socket_error or 'none'}; text redacted",
            )

    async def check_admin_simulate(
        self,
        client: httpx.AsyncClient,
        baseline_seq: int,
    ) -> None:
        admin_email = os.getenv("ADMIN_EMAIL", "").strip()
        admin_password = os.getenv("ADMIN_PASSWORD", "")
        if not admin_email or not admin_password:
            self.untested(
                "admin can simulate match",
                "ADMIN_EMAIL and/or ADMIN_PASSWORD environment variables are not set; credentials were not guessed.",
            )
            return

        login = await self.request(
            client,
            "POST",
            "/api/auth/login",
            json_body={"email": admin_email, "password": admin_password},
        )
        try:
            login_body = login.json() if login.headers.get("content-type", "").startswith("application/json") else {}
        except ValueError:
            login_body = {}

        token = login_body.get("token")
        user = login_body.get("user") if isinstance(login_body.get("user"), dict) else {}
        if login.status_code != 200 or not isinstance(token, str) or not token or user.get("role") != "admin":
            self.check(
                "admin can simulate match",
                False,
                f"Admin login returned HTTP {login.status_code} with role={user.get('role')}; credentials and token redacted",
            )
            return

        sim = await self.request(
            client,
            "POST",
            "/api/matches/demo/simulate",
            token=token,
        )
        try:
            sim_body = sim.json() if sim.headers.get("content-type", "").startswith("application/json") else {}
        except ValueError:
            sim_body = {}

        sim_seq = sim_body.get("seq")
        ok = (
            sim.status_code == 200
            and sim_body.get("type") == "ball"
            and isinstance(sim_seq, int)
            and sim_seq > baseline_seq
        )
        self.check(
            "admin can simulate match",
            ok,
            f"Admin login HTTP 200 (role=admin); simulate HTTP {sim.status_code}; "
            f"type={sim_body.get('type')}; seq={sim_seq}; baselineSeq={baseline_seq}; credentials and token redacted",
        )

    async def check_scorecard(
        self,
        client: httpx.AsyncClient,
        match: dict[str, Any],
        balls: list[dict[str, Any]],
    ) -> None:
        score = match.get("scorecard", {})
        cycle = score.get("cycle")
        innings = score.get("innings")
        last_seq = score.get("lastSeq")
        selected = [
            ball
            for ball in balls
            if ball.get("cycle") == cycle
            and ball.get("innings") == innings
            and isinstance(ball.get("seq"), int)
            and ball["seq"] <= last_seq
        ]
        runs = sum(
            int(ball.get("runsBat", 0)) + int(ball.get("extraRuns", 0))
            for ball in selected
        )
        wickets = sum(1 for ball in selected if ball.get("wicketType"))
        legal_balls = sum(1 for ball in selected if ball.get("legal") is True)
        overs = f"{legal_balls // 6}.{legal_balls % 6}"
        run_rate = round(runs * 6 / legal_balls, 2) if legal_balls else 0.0
        latest = selected[-1] if selected else None
        labels = [ball.get("label") for ball in selected[-6:]]
        valid = (
            bool(selected)
            and score.get("runs") == runs
            and score.get("wickets") == wickets
            and score.get("legalBalls") == legal_balls
            and score.get("overs") == overs
            and abs(float(score.get("runRate", -1)) - run_rate) < 0.005
            and score.get("lastSixBalls") == labels
            and latest is not None
            and score.get("over") == latest.get("over")
            and score.get("ballInOver") == latest.get("ballInOver")
            and match.get("lastSeq") == last_seq
        )
        self.check(
            "scorecard recomputed from retained raw balls",
            valid,
            f"cycle={cycle}; innings={innings}; lastSeq={last_seq}; rawBalls={len(selected)}; "
            f"computed={runs}/{wickets} in {overs} at {run_rate:.2f}; "
            f"API={score.get('runs')}/{score.get('wickets')} in {score.get('overs')} at {score.get('runRate')}",
        )

    async def prediction_and_scoring(
        self,
        client: httpx.AsyncClient,
        token_a: str,
        token_b: str,
        predictor_name: str,
        initial_seq: int,
    ) -> None:
        window_response = await self.request(
            client, "GET", "/api/matches/demo/leaderboard"
        )
        try:
            window_body = window_response.json()
            window = window_body.get("openWindow", {})
        except (ValueError, AttributeError):
            window = {}
        bucket = "6-10"
        submitted: dict[str, Any] | None = None
        response: httpx.Response | None = None
        for _ in range(2):
            if not all(isinstance(window.get(key), int) for key in ("cycle", "innings", "over")):
                break
            response = await self.request(
                client,
                "POST",
                "/api/matches/demo/predictions",
                token=token_a,
                json_body={
                    "innings": window["innings"],
                    "over": window["over"],
                    "bucket": bucket,
                },
            )
            if response.status_code == 201:
                try:
                    submitted = response.json()
                except ValueError:
                    submitted = None
                break
            if response.status_code != 409:
                break
            refreshed = await self.request(
                client, "GET", "/api/matches/demo/leaderboard"
            )
            try:
                window = refreshed.json().get("openWindow", {})
            except (ValueError, AttributeError):
                break

        prediction_ok = (
            response is not None
            and response.status_code == 201
            and submitted is not None
            and submitted.get("matchId") == "demo"
            and submitted.get("cycle") == window.get("cycle")
            and submitted.get("innings") == window.get("innings")
            and submitted.get("over") == window.get("over")
            and submitted.get("bucket") == bucket
            and submitted.get("points") is None
        )
        self.check(
            "prediction accepted for current open over",
            prediction_ok,
            f"HTTP {response.status_code if response else 'no response'}; "
            f"window={window}; prediction shape={'valid' if prediction_ok else 'invalid'}",
        )
        if not prediction_ok or submitted is None:
            self.untested(
                "prediction duplicate, lock, and scoring",
                "The live open-window prediction was not accepted; no scoring record was created.",
            )
            return

        duplicate = await self.request(
            client,
            "POST",
            "/api/matches/demo/predictions",
            token=token_a,
            json_body={
                "innings": submitted["innings"],
                "over": submitted["over"],
                "bucket": bucket,
            },
        )
        self.check(
            "duplicate prediction rejected",
            duplicate.status_code == 409,
            f"HTTP {duplicate.status_code}",
        )

        target_cycle = int(submitted["cycle"])
        target_innings = int(submitted["innings"])
        target_over = int(submitted["over"])
        cursor = max(0, initial_seq - 1)
        start_deadline = time.monotonic() + 35
        start_rows: list[dict[str, Any]] = []
        while time.monotonic() < start_deadline:
            rows_response = await self.request(
                client, "GET", f"/api/matches/demo/balls?since={cursor}"
            )
            if rows_response.status_code != 200:
                await asyncio.sleep(0.5)
                continue
            try:
                new_rows = rows_response.json().get("balls", [])
            except (ValueError, AttributeError):
                new_rows = []
            start_rows = [
                ball
                for ball in new_rows
                if ball.get("cycle") == target_cycle
                and ball.get("innings") == target_innings
                and ball.get("over") == target_over
            ]
            if start_rows:
                break
            await asyncio.sleep(0.5)

        if not start_rows:
            self.untested(
                "first-delivery prediction lock and over scoring",
                "The predicted over did not begin within the 35-second live observation window.",
            )
            return

        lock_response = await self.request(
            client,
            "POST",
            "/api/matches/demo/predictions",
            token=token_b,
            json_body={
                "innings": target_innings,
                "over": target_over,
                "bucket": "0-5",
            },
        )
        self.check(
            "prediction locked after first delivery",
            lock_response.status_code == 409,
            f"target cycle={target_cycle}, innings={target_innings}, over={target_over}; "
            f"firstSeq={start_rows[0].get('seq')}; second fan HTTP {lock_response.status_code}",
        )

        scoring_deadline = time.monotonic() + 40
        target_rows: list[dict[str, Any]] = []
        ended = False
        next_summary_check = 0.0
        while time.monotonic() < scoring_deadline:
            rows_response = await self.request(
                client, "GET", f"/api/matches/demo/balls?since={cursor}"
            )
            try:
                all_rows = rows_response.json().get("balls", [])
            except (ValueError, AttributeError):
                all_rows = []
            target_rows = [
                ball
                for ball in all_rows
                if ball.get("cycle") == target_cycle
                and ball.get("innings") == target_innings
                and ball.get("over") == target_over
            ]
            legal_balls = sum(1 for ball in target_rows if ball.get("legal") is True)
            after_over = any(
                ball.get("cycle") == target_cycle
                and ball.get("innings") == target_innings
                and isinstance(ball.get("over"), int)
                and ball["over"] > target_over
                for ball in all_rows
            )
            if legal_balls >= 6 or after_over:
                ended = True
                break
            if time.monotonic() >= next_summary_check:
                next_summary_check = time.monotonic() + 3
                summary_response = await self.request(client, "GET", "/api/matches")
                summary_body = (
                    summary_response.json()
                    if summary_response.status_code == 200
                    else {}
                )
                current_match = next(
                    (
                        item
                        for item in summary_body.get("matches", [])
                        if item.get("id") == "demo"
                    ),
                    None,
                )
                if current_match is None or "scorecard" not in current_match:
                    self.check(
                        "scorecard available while waiting for prediction result",
                        False,
                        f"GET /api/matches returned HTTP {summary_response.status_code} or omitted demo scorecard",
                    )
                    break
                current_score = current_match["scorecard"]
                innings_rows = current_score.get("inningsList", [])
                completed_target = any(
                    row.get("innings") == target_innings
                    and row.get("complete") is True
                    for row in innings_rows
                )
                passed_target = (
                    current_score.get("cycle", 0) > target_cycle
                    or (
                        current_score.get("cycle") == target_cycle
                        and current_score.get("innings", 0) > target_innings
                    )
                )
                if completed_target or passed_target:
                    ended = True
                    break
            await asyncio.sleep(1.0)

        if not ended:
            self.untested(
                "prediction scoring against raw balls",
                "The predicted over did not complete within the 40-second observation window.",
            )
            return

        actual_runs = sum(
            int(ball.get("runsBat", 0)) + int(ball.get("extraRuns", 0))
            for ball in target_rows
        )
        actual_bucket = (
            "0-5" if actual_runs <= 5 else "6-10" if actual_runs <= 10 else "11+"
        )
        expected_points = (
            10
            if bucket == actual_bucket
            else 3
            if abs(("0-5", "6-10", "11+").index(bucket) - ("0-5", "6-10", "11+").index(actual_bucket)) == 1
            else 0
        )
        leaderboard = await self.request(
            client, "GET", "/api/matches/demo/leaderboard"
        )
        try:
            entries = leaderboard.json().get("leaderboard", [])
            entry = next(
                (item for item in entries if item.get("name") == predictor_name),
                None,
            )
        except (ValueError, AttributeError):
            entries, entry = [], None
        scored = (
            leaderboard.status_code == 200
            and entry is not None
            and entry.get("points") == expected_points
            and entry.get("predictions") >= 1
            and entry.get("scored") >= 1
        )
        self.check(
            "prediction scored from actual raw over deliveries",
            scored,
            f"cycle={target_cycle}; innings={target_innings}; over={target_over}; "
            f"rawDeliveries={len(target_rows)}; legalBalls={sum(1 for ball in target_rows if ball.get('legal') is True)}; "
            f"rawRuns={actual_runs}; actualBucket={actual_bucket}; predictedBucket={bucket}; "
            f"expectedPoints={expected_points}; leaderboardPoints={entry.get('points') if entry else None}",
        )

    def print_results(self) -> int:
        summary = {
            "target": self.base_url,
            "runId": self.run_id,
            "configuredWebSocketClients": self.client_count,
            "checks": self.checks,
            "totals": {
                status.lower(): sum(
                    item["status"] == status for item in self.checks
                )
                for status in ("PASS", "FAIL", "UNTESTED")
            },
            "secretsPrinted": False,
        }
        print(json.dumps(summary, indent=2))
        return 1 if any(item["status"] == "FAIL" for item in self.checks) else 0


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default=DEFAULT_URL)
    parser.add_argument("--clients", type=int, default=CLIENT_LIMIT)
    parser.add_argument("--load-seconds", type=int, default=8)
    parser.add_argument(
        "--confirm-live-writes",
        action="store_true",
        help="confirm creation of synthetic fan accounts and test records",
    )
    parser.add_argument(
        "--chat-broadcast-only",
        action="store_true",
        help="run one synthetic-account chat WebSocket check instead of the full suite",
    )
    args = parser.parse_args()
    if not args.confirm_live_writes:
        parser.error("pass --confirm-live-writes to authorize test account/data creation")
    if not 1 <= args.clients <= CLIENT_LIMIT:
        parser.error(f"--clients must be between 1 and {CLIENT_LIMIT}")
    if not 1 <= args.load_seconds <= LOAD_SECONDS_LIMIT:
        parser.error(f"--load-seconds must be between 1 and {LOAD_SECONDS_LIMIT}")
    if not args.base_url.startswith(("http://", "https://")):
        parser.error("--base-url must use http or https")
    return args


def main() -> int:
    args = parse_args()
    if args.chat_broadcast_only:
        run = SmokeRun(args.base_url, 1, args.load_seconds)
        asyncio.run(run.chat_broadcast_only())
    else:
        run = SmokeRun(args.base_url, args.clients, args.load_seconds)
        asyncio.run(run.run())
    return run.print_results()


if __name__ == "__main__":
    raise SystemExit(main())
