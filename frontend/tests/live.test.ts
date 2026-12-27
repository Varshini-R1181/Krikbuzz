import assert from "node:assert/strict";
import test from "node:test";
import {
  advanceCursorFromBalls,
  calcBackoffMs,
  cleanCommentaryPunctuation,
  formatOverBall,
  getBallBadge,
  getChaseFigures,
  getShortBallTone,
  isSinceStale,
  mergeBall,
  mergeBallSnapshot,
  parseBallMessage,
  pickNewerScorecard,
} from "../src/lib/live.ts";
import type { BallMessage, MatchScorecard } from "../src/lib/types.ts";

function makeBall(seq: number, overrides: Partial<BallMessage> = {}): BallMessage {
  return {
    type: "ball",
    seq,
    matchId: "demo",
    cycle: 1,
    innings: 1,
    over: 1,
    ballInOver: 1,
    striker: "A1",
    nonStriker: "A2",
    bowler: "B1",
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

test("calcBackoffMs grows exponentially, caps, and applies jitter", () => {
  assert.equal(calcBackoffMs(0, 500, 15000, () => 0), 500);
  assert.equal(calcBackoffMs(1, 500, 15000, () => 0), 1000);
  assert.equal(calcBackoffMs(2, 500, 15000, () => 0), 2000);
  assert.equal(calcBackoffMs(10, 500, 15000, () => 0), 15000);
  // With max jitter (randomFn = 1), adds 30%.
  assert.equal(calcBackoffMs(1, 500, 15000, () => 1), 1300);
});

test("parseBallMessage rejects non-ball, commentary, and invalid seq messages", () => {
  assert.equal(parseBallMessage(null), null);
  assert.equal(parseBallMessage({ type: "commentary", ballSeq: 5, text: "Shot!" }), null);
  assert.equal(parseBallMessage({ type: "ball", seq: 0 }), null);
  assert.equal(parseBallMessage({ type: "ball", seq: -2 }), null);
  assert.equal(parseBallMessage({ type: "ball", seq: "5" }), null);
  assert.equal(parseBallMessage(makeBall(7))?.seq, 7);
});

test("mergeBall suppresses duplicates, preserves ordering, and caps retained feed size", () => {
  let state = mergeBall([], makeBall(1));
  state = mergeBall(state.balls, makeBall(3));
  // Duplicate seq 3 is ignored.
  const dup = mergeBall(state.balls, makeBall(3));
  assert.equal(dup.added, false);
  assert.deepEqual(dup.balls.map((b) => b.seq), [1, 3]);

  // Out-of-order seq 2 is inserted in ascending order.
  const ooo = mergeBall(dup.balls, makeBall(2));
  assert.equal(ooo.added, true);
  assert.deepEqual(ooo.balls.map((b) => b.seq), [1, 2, 3]);
  assert.equal(ooo.lastSeq, 3);

  // Max item cap keeps newest deliveries.
  const capped = mergeBall(ooo.balls, makeBall(4), 2);
  assert.deepEqual(capped.balls.map((b) => b.seq), [3, 4]);
});

test("mergeBallSnapshot replaces stale history but keeps new-cycle balls received during resync", () => {
  const snapshot = [
    makeBall(500, { cycle: 4 }),
    makeBall(501, { cycle: 4 }),
  ];
  const current = [
    makeBall(480, { cycle: 3 }),
    makeBall(501, { cycle: 4 }),
    makeBall(502, { cycle: 5 }),
    makeBall(503, { cycle: 5 }),
  ];

  assert.deepEqual(
    mergeBallSnapshot(snapshot, current).map((ball) => [ball.seq, ball.cycle]),
    [[500, 4], [501, 4], [502, 5], [503, 5]]
  );
});

test("mergeBallSnapshot deduplicates overlapping REST and live balls after retention reset", () => {
  const snapshot = [
    makeBall(900, { cycle: 8 }),
    makeBall(901, { cycle: 8 }),
  ];
  const current = [
    makeBall(850, { cycle: 7 }),
    makeBall(901, { cycle: 8, runsBat: 6 }),
    makeBall(902, { cycle: 8 }),
  ];

  assert.deepEqual(
    mergeBallSnapshot(snapshot, current).map((ball) => ball.seq),
    [900, 901, 902]
  );
});

test("getBallBadge always returns explicit text labels for wickets, boundaries, and extras", () => {
  assert.deepEqual(getBallBadge(makeBall(1, { runsBat: 4 })), {
    short: "4",
    textLabel: "FOUR",
    tone: "boundary",
  });
  assert.deepEqual(getBallBadge(makeBall(2, { runsBat: 6 })), {
    short: "6",
    textLabel: "SIX",
    tone: "boundary",
  });
  assert.deepEqual(
    getBallBadge(makeBall(3, { wicketType: "run_out", playerOut: "A1" })),
    {
      short: "W",
      textLabel: "WICKET (run out)",
      tone: "wicket",
    }
  );
  assert.deepEqual(
    getBallBadge(makeBall(4, { extraType: "wide", extraRuns: 1, legal: false })),
    {
      short: "Wd",
      textLabel: "WIDE",
      tone: "extra",
    }
  );
  assert.deepEqual(
    getBallBadge(makeBall(5, { extraType: "noball", extraRuns: 1, runsBat: 4, legal: false })),
    {
      short: "Nb+4",
      textLabel: "NO BALL + 4",
      tone: "boundary",
    }
  );
  assert.equal(getShortBallTone("W"), "wicket");
  assert.equal(getShortBallTone("6"), "boundary");
  assert.equal(getShortBallTone("Wd"), "extra");
  assert.equal(formatOverBall(makeBall(6, { over: 2, ballInOver: 4 })), "1.4");
});

test("getChaseFigures derives the required rate and handles completed or unavailable chases", () => {
  const chasing = {
    innings: 2,
    target: 121,
    runs: 54,
    legalBalls: 42,
  } as MatchScorecard;
  assert.deepEqual(getChaseFigures(chasing), {
    runsNeeded: 67,
    ballsRemaining: 78,
    requiredRunRate: 67 * 6 / 78,
  });
  assert.deepEqual(
    getChaseFigures({ ...chasing, runs: 121 }),
    { runsNeeded: 0, ballsRemaining: 78, requiredRunRate: 0 }
  );
  assert.deepEqual(
    getChaseFigures({ ...chasing, legalBalls: 120 }),
    { runsNeeded: 67, ballsRemaining: 0, requiredRunRate: null }
  );
  assert.equal(getChaseFigures({ ...chasing, innings: 1 }), null);
  assert.equal(getChaseFigures({ ...chasing, target: null }), null);
});

test("cursor advances only from balls received and ignores stale score summaries", () => {
  // Score summary arriving ahead of balls must NOT advance cursor.
  assert.equal(advanceCursorFromBalls(0, []), 0);
  assert.equal(advanceCursorFromBalls(5, [makeBall(3), makeBall(4)]), 5);
  assert.equal(advanceCursorFromBalls(5, [makeBall(6), makeBall(8)]), 8);

  const older = { lastSeq: 10, runs: 40, wickets: 1 } as MatchScorecard;
  const newer = { lastSeq: 12, runs: 46, wickets: 1 } as MatchScorecard;
  assert.equal(pickNewerScorecard(null, older), older);
  assert.equal(pickNewerScorecard(newer, older), newer);
  assert.equal(pickNewerScorecard(older, newer), newer);
});

test("isSinceStale flags cursors older than retained history", () => {
  assert.equal(isSinceStale(0, 50), false);
  assert.equal(isSinceStale(49, 50), false);
  assert.equal(isSinceStale(50, 50), false);
  assert.equal(isSinceStale(48, 50), true);
  assert.equal(isSinceStale(10, null), false);
});

test("cleanCommentaryPunctuation removes double punctuation without harming normal lines", () => {
  assert.equal(
    cleanCommentaryPunctuation("FOUR off Yash Gupta!."),
    "FOUR off Yash Gupta!"
  );
  assert.equal(
    cleanCommentaryPunctuation("What a shot?. Really.."),
    "What a shot? Really."
  );
  assert.equal(
    cleanCommentaryPunctuation("Dot ball from Yash Gupta to Aarav Sharma."),
    "Dot ball from Yash Gupta to Aarav Sharma."
  );
  assert.equal(
    cleanCommentaryPunctuation("SIX!! Huge hit !"),
    "SIX! Huge hit!"
  );
});
