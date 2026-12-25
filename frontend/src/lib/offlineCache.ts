import type { BallMessage, MatchScorecard } from "./types";

export const OFFLINE_CACHE_KEY = "krikbuzz_offline_snapshot_v1";
const MAX_CACHED_BALLS = 180;

export interface OfflineSnapshot {
  scorecard: MatchScorecard | null;
  balls: BallMessage[];
  updatedAt: string;
}

export interface StorageLike {
  getItem: (key: string) => string | null;
  setItem: (key: string, value: string) => void;
}

function getDefaultStorage(): StorageLike | null {
  try {
    if (typeof window !== "undefined" && window.localStorage) {
      return window.localStorage;
    }
  } catch {
    return null;
  }
  return null;
}

export function loadOfflineSnapshot(
  storage: StorageLike | null = getDefaultStorage()
): OfflineSnapshot | null {
  if (!storage) return null;
  try {
    const raw = storage.getItem(OFFLINE_CACHE_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as Record<string, unknown>;
    if (!parsed || typeof parsed !== "object") return null;

    const updatedAt = typeof parsed.updatedAt === "string" ? parsed.updatedAt : "";
    if (!updatedAt) return null;

    const ballsRaw = Array.isArray(parsed.balls) ? parsed.balls : [];
    const balls = ballsRaw.filter(
      (b): b is BallMessage =>
        Boolean(b) &&
        typeof b === "object" &&
        (b as Record<string, unknown>).type === "ball" &&
        typeof (b as Record<string, unknown>).seq === "number" &&
        Number.isInteger((b as Record<string, unknown>).seq) &&
        ((b as Record<string, unknown>).seq as number) > 0
    );

    const scorecard =
      parsed.scorecard && typeof parsed.scorecard === "object"
        ? (parsed.scorecard as MatchScorecard)
        : null;

    if (!scorecard && balls.length === 0) return null;
    return {
      scorecard,
      balls: balls.slice(-MAX_CACHED_BALLS),
      updatedAt,
    };
  } catch {
    return null;
  }
}

export function saveOfflineSnapshot(
  scorecard: MatchScorecard | null,
  balls: BallMessage[],
  updatedAt: string = new Date().toISOString(),
  storage: StorageLike | null = getDefaultStorage()
): void {
  if (!storage) return;
  if (!scorecard && balls.length === 0) return;
  try {
    const snapshot: OfflineSnapshot = {
      scorecard,
      balls: balls.slice(-MAX_CACHED_BALLS),
      updatedAt,
    };
    storage.setItem(OFFLINE_CACHE_KEY, JSON.stringify(snapshot));
  } catch {
    // Ignore storage quota or private browsing errors.
  }
}

export function formatOfflineTimestamp(isoString: string): string {
  const dt = new Date(isoString);
  if (Number.isNaN(dt.getTime())) return isoString;
  return dt.toLocaleString(undefined, {
    day: "numeric",
    month: "short",
    hour: "numeric",
    minute: "2-digit",
  });
}

/**
 * Policy mirror matching public/sw.js so unit tests can assert what is never cached.
 */
export function shouldCacheAppShellUrl(rawUrl: string, method: string, origin: string): boolean {
  if (method.toUpperCase() !== "GET") return false;
  let url: URL;
  try {
    url = new URL(rawUrl, origin);
  } catch {
    return false;
  }
  if (url.origin !== origin) return false;
  if (url.pathname === "/api" || url.pathname.startsWith("/api/")) return false;
  if (url.pathname === "/ws" || url.pathname.startsWith("/ws/")) return false;
  if (url.pathname === "/sw.js") return false;
  return true;
}
