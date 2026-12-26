import assert from "node:assert/strict";
import test from "node:test";
import { computeCatchUpSummary, isReplayedBall } from "../src/lib/catchUp.ts";
import type { BallMessage } from "../src/lib/types.ts";

function makeBall(seq: number, overrides: Partial<BallMessage> = {}): BallMessage {
  return {
    type: "ball",
    seq,
    matchId: "demo",
    cycle: 1,
    innings: 1,
    over: 1,
    ballInOver: 1,
    striker: "Aarav Sharma",
    nonStriker: "Kabir Mehta",
    bowler: "Yash Gupta",
    runsBat: 0,
    extraType: null,
    extraRuns: 0,
    wicketType: null,
    playerOut: null,
    legal: true,
    label: "0",
    createdAt: null,
    ...overrides,
  };
}

test("computeCatchUpSummary returns null for empty list", () => {
  assert.equal(computeCatchUpSummary([]), null);
});

test("computeCatchUpSummary sums runs, extras, wickets, and bat boundaries without double-counting", () => {
  const balls = [
    // Normal 4
    makeBall(11, { runsBat: 4, striker: "Aarav Sharma" }),
    // Duplicate seq 11 (e.g. REST + WS overlap) must be ignored
    makeBall(11, { runsBat: 4, striker: "Aarav Sharma" }),
    // Wide + 1 extra run (total 2 runs, not a boundary)
    makeBall(12, { extraType: "wide", extraRuns: 2, legal: false }),
    // Bye 4 (total 4 runs, NOT counted as a bat boundary)
    makeBall(13, { extraType: "bye", extraRuns: 4, runsBat: 0 }),
    // Six off no-ball (total 7 runs, IS counted as a six/boundary)
    makeBall(14, { extraType: "noball", extraRuns: 1, runsBat: 6, legal: false, striker: "Kabir Mehta" }),
    // Wicket (run out)
    makeBall(15, { wicketType: "run_out", playerOut: "Kabir Mehta", runsBat: 0 }),
  ];

  const summary = computeCatchUpSummary(balls);
  assert.ok(summary);
  assert.equal(summary.ballsCount, 5);
  assert.equal(summary.fromSeq, 11);
  assert.equal(summary.toSeq, 15);
  assert.equal(summary.runs, 4 + 2 + 4 + 7 + 0);
  assert.equal(summary.wickets, 1);
  assert.equal(summary.fours, 1);
  assert.equal(summary.sixes, 1);
  assert.equal(summary.boundaries, 2);
  assert.deepEqual(summary.keyMoments, [
    "W: Kabir Mehta (run out)",
    "4: Aarav Sharma",
    "6: Kabir Mehta",
  ]);
});

test("isReplayedBall distinguishes DB replay from live broadcast balls", () => {
  const replayed = makeBall(12); // no sentAt
  const live = makeBall(12, { sentAt: 1798233872416 });
  assert.equal(isReplayedBall(replayed, 11), true);
  assert.equal(isReplayedBall(replayed, 12), false);
  assert.equal(isReplayedBall(live, 11), false);
});
