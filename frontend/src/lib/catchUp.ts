import type { BallMessage } from "./types";

export interface CatchUpSummary {
  ballsCount: number;
  fromSeq: number;
  toSeq: number;
  runs: number;
  wickets: number;
  fours: number;
  sixes: number;
  boundaries: number;
  keyMoments: string[];
}

/**
 * Replayed balls (from DB catch-up via WS or REST) omit `sentAt`;
 * live broadcast balls always include server `sentAt`.
 */
export function isReplayedBall(ball: BallMessage, sinceSeq: number): boolean {
  return ball.seq > sinceSeq && typeof ball.sentAt !== "number";
}

/**
 * Compute a Catch-me-up card strictly by code from replayed deliveries (no LLM).
 */
export function computeCatchUpSummary(rawBalls: BallMessage[]): CatchUpSummary | null {
  if (!rawBalls.length) return null;

  // Deduplicate by seq so overlapping REST + WS replay never double-counts.
  const bySeq = new Map<number, BallMessage>();
  for (const ball of rawBalls) {
    if (ball && typeof ball.seq === "number" && Number.isInteger(ball.seq) && ball.seq > 0) {
      bySeq.set(ball.seq, ball);
    }
  }
  const balls = Array.from(bySeq.values()).sort((a, b) => a.seq - b.seq);
  if (!balls.length) return null;

  let runs = 0;
  let wickets = 0;
  let fours = 0;
  let sixes = 0;
  const wicketMoments: string[] = [];
  const boundaryMoments: string[] = [];

  for (const ball of balls) {
    runs += (ball.runsBat || 0) + (ball.extraRuns || 0);

    if (ball.wicketType) {
      wickets += 1;
      const outName = ball.playerOut || ball.striker;
      const kind = ball.wicketType.replace("_", " ");
      wicketMoments.push(`W: ${outName} (${kind})`);
    }

    const isBatRun = ball.extraType !== "bye" && ball.extraType !== "legbye";
    if (isBatRun && ball.runsBat === 4) {
      fours += 1;
      boundaryMoments.push(`4: ${ball.striker}`);
    } else if (isBatRun && ball.runsBat === 6) {
      sixes += 1;
      boundaryMoments.push(`6: ${ball.striker}`);
    }
  }

  return {
    ballsCount: balls.length,
    fromSeq: balls[0].seq,
    toSeq: balls[balls.length - 1].seq,
    runs,
    wickets,
    fours,
    sixes,
    boundaries: fours + sixes,
    // Prioritize wickets, then boundaries, capped at 3 concise moments.
    keyMoments: [...wicketMoments, ...boundaryMoments].slice(0, 3),
  };
}
