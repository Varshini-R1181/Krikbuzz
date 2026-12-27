import type { BallMessage, MatchScorecard } from "./types";

const MAX_FEED_BALLS = 180;

/**
 * Compute exponential backoff delay with jitter (SPEC section 5).
 * Returns milliseconds between base*2^attempt and 1.3 * min(cap, base*2^attempt).
 */
export function calcBackoffMs(
  attempt: number,
  baseMs = 500,
  capMs = 15000,
  randomFn: () => number = Math.random
): number {
  const exp = Math.min(capMs, baseMs * Math.pow(2, Math.max(0, attempt)));
  const jitter = Math.max(0, Math.min(1, randomFn())) * 0.3 * exp;
  return Math.round(exp + jitter);
}

/**
 * Safely parse an incoming WebSocket message as a BallMessage.
 * Ignores non-ball messages (e.g. commentary, chat) or malformed payloads.
 */
export function parseBallMessage(raw: unknown): BallMessage | null {
  if (!raw || typeof raw !== "object") return null;
  const msg = raw as Record<string, unknown>;
  if (msg.type !== "ball") return null;
  if (typeof msg.seq !== "number" || !Number.isInteger(msg.seq) || msg.seq <= 0) return null;
  return raw as BallMessage;
}

/**
 * Merge a ball into an ascending sequence list, suppressing duplicates
 * and keeping the list ordered by `seq`.
 */
export function mergeBall(
  existing: BallMessage[],
  incoming: BallMessage,
  maxItems = MAX_FEED_BALLS
): { balls: BallMessage[]; lastSeq: number; added: boolean } {
  const prevLast = existing.length > 0 ? existing[existing.length - 1].seq : 0;
  if (existing.some((b) => b.seq === incoming.seq)) {
    return { balls: existing, lastSeq: Math.max(prevLast, incoming.seq), added: false };
  }

  let next: BallMessage[];
  if (incoming.seq > prevLast) {
    next = [...existing, incoming];
  } else {
    next = [...existing, incoming].sort((a, b) => a.seq - b.seq);
  }

  if (next.length > maxItems) {
    next = next.slice(next.length - maxItems);
  }

  return {
    balls: next,
    lastSeq: next[next.length - 1].seq,
    added: true,
  };
}

/**
 * Replace retained history with a REST snapshot while preserving newer balls
 * that arrived over the live connection during the fetch.
 */
export function mergeBallSnapshot(
  snapshot: BallMessage[],
  current: BallMessage[],
  maxItems = MAX_FEED_BALLS
): BallMessage[] {
  const bySeq = new Map<number, BallMessage>();
  let snapshotLastSeq = 0;
  let snapshotCycle = 0;

  for (const ball of snapshot) {
    bySeq.set(ball.seq, ball);
    snapshotLastSeq = Math.max(snapshotLastSeq, ball.seq);
    snapshotCycle = Math.max(snapshotCycle, ball.cycle);
  }

  for (const ball of current) {
    if (
      (ball.seq > snapshotLastSeq || ball.cycle > snapshotCycle) &&
      !bySeq.has(ball.seq)
    ) {
      bySeq.set(ball.seq, ball);
    }
  }

  return [...bySeq.values()]
    .sort((a, b) => a.seq - b.seq)
    .slice(-maxItems);
}

/**
 * Build WebSocket URL pointing at the current host for `/ws?matchId=<id>&since=<seq>`.
 */
export function buildWsUrl(matchId: string, since: number): string {
  const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
  const safeSince = Math.max(0, Math.floor(since));
  return `${proto}//${window.location.host}/ws?matchId=${encodeURIComponent(matchId)}&since=${safeSince}`;
}

export interface BallBadge {
  short: string;
  textLabel: string;
  tone: "wicket" | "boundary" | "extra" | "normal";
}

export interface ChaseFigures {
  runsNeeded: number;
  ballsRemaining: number;
  requiredRunRate: number | null;
}

export function getChaseFigures(scorecard: MatchScorecard): ChaseFigures | null {
  if (scorecard.innings !== 2 || scorecard.target === null) return null;

  const ballsRemaining = Math.max(0, 120 - scorecard.legalBalls);
  const runsNeeded = Math.max(0, scorecard.target - scorecard.runs);
  return {
    runsNeeded,
    ballsRemaining,
    requiredRunRate:
      ballsRemaining > 0 ? (runsNeeded * 6) / ballsRemaining : null,
  };
}

/**
 * Return both a compact chip label and explicit text label so colour is never
 * the only signal for wickets or boundaries (SPEC section 8).
 */
export function getBallBadge(ball: BallMessage): BallBadge {
  if (ball.wicketType) {
    return {
      short: "W",
      textLabel: `WICKET (${ball.wicketType.replace("_", " ")})`,
      tone: "wicket",
    };
  }
  if (ball.extraType === "wide") {
    const extra = Math.max(0, ball.extraRuns - 1);
    return {
      short: extra > 0 ? `Wd+${extra}` : "Wd",
      textLabel: extra > 0 ? `WIDE + ${extra}` : "WIDE",
      tone: "extra",
    };
  }
  if (ball.extraType === "noball") {
    return {
      short: ball.runsBat > 0 ? `Nb+${ball.runsBat}` : "Nb",
      textLabel: ball.runsBat > 0 ? `NO BALL + ${ball.runsBat}` : "NO BALL",
      tone: ball.runsBat === 4 || ball.runsBat === 6 ? "boundary" : "extra",
    };
  }
  if (ball.extraType === "bye") {
    return {
      short: `B${ball.extraRuns}`,
      textLabel: `BYE ${ball.extraRuns}`,
      tone: "extra",
    };
  }
  if (ball.extraType === "legbye") {
    return {
      short: `Lb${ball.extraRuns}`,
      textLabel: `LEG BYE ${ball.extraRuns}`,
      tone: "extra",
    };
  }
  if (ball.runsBat === 4) {
    return { short: "4", textLabel: "FOUR", tone: "boundary" };
  }
  if (ball.runsBat === 6) {
    return { short: "6", textLabel: "SIX", tone: "boundary" };
  }
  if (ball.runsBat === 0) {
    return { short: "0", textLabel: "DOT", tone: "normal" };
  }
  return {
    short: String(ball.runsBat),
    textLabel: ball.runsBat === 1 ? "1 RUN" : `${ball.runsBat} RUNS`,
    tone: "normal",
  };
}

export function getShortBallTone(label: string): BallBadge["tone"] {
  if (label === "W") return "wicket";
  if (label === "4" || label === "6" || label.endsWith("+4") || label.endsWith("+6")) {
    return "boundary";
  }
  if (label.startsWith("Wd") || label.startsWith("Nb") || label.startsWith("B") || label.startsWith("Lb")) {
    return "extra";
  }
  return "normal";
}

export function formatOverBall(ball: BallMessage): string {
  // Display cricket over.ball notation using 0-based over prefix (over 1, ball 3 -> "0.3").
  return `${Math.max(0, ball.over - 1)}.${ball.ballInOver}`;
}

/**
 * Advance the reconnect cursor ONLY from balls actually received by the client.
 * Never advance from score summaries or match metadata.
 */
export function advanceCursorFromBalls(cursor: number, balls: BallMessage[]): number {
  let next = cursor;
  for (const ball of balls) {
    if (ball.seq > next) {
      next = ball.seq;
    }
  }
  return next;
}

/**
 * Keep the newer scorecard when concurrent score fetches resolve out of order.
 */
export function pickNewerScorecard(
  current: MatchScorecard | null,
  incoming: MatchScorecard
): MatchScorecard {
  if (!current) return incoming;
  if (incoming.cycle > current.cycle) return incoming;
  if (incoming.cycle === current.cycle && incoming.lastSeq >= current.lastSeq) return incoming;
  return current;
}

/**
 * Return true when a client's reconnect cursor is older than retained history.
 */
export function isSinceStale(since: number, minRetainedSeq: number | null): boolean {
  return since > 0 && minRetainedSeq !== null && since < minRetainedSeq - 1;
}

/**
 * Clean accidental double punctuation in commentary lines (e.g. "FOUR off Yash Gupta!.").
 */
export function cleanCommentaryPunctuation(text: string): string {
  return text
    .replace(/([!?])\s*\.+/g, "$1")
    .replace(/\.\s*([!?])/g, "$1")
    .replace(/!{2,}/g, "!")
    .replace(/\?{2,}/g, "?")
    .replace(/\.{2}(?!\.)/g, ".")
    .replace(/\s+([.,!?])/g, "$1")
    .trim();
}
