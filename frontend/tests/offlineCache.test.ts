import assert from "node:assert/strict";
import test from "node:test";
import { advanceCursorFromBalls, mergeBall } from "../src/lib/live.ts";
import {
  formatOfflineTimestamp,
  loadOfflineSnapshot,
  OFFLINE_CACHE_KEY,
  saveOfflineSnapshot,
  shouldCacheAppShellUrl,
  type StorageLike,
} from "../src/lib/offlineCache.ts";
import type { BallMessage, MatchScorecard } from "../src/lib/types.ts";

function createMemoryStorage(): StorageLike {
  const map = new Map<string, string>();
  return {
    getItem: (key) => map.get(key) ?? null,
    setItem: (key, value) => {
      map.set(key, value);
    },
  };
}

function makeBall(seq: number): BallMessage {
  return {
    type: "ball",
    seq,
    matchId: "demo",
    cycle: 1,
    innings: 1,
    over: 1,
    ballInOver: seq,
    striker: "Aarav",
    nonStriker: "Kabir",
    bowler: "Yash",
    runsBat: 1,
    extraType: null,
    extraRuns: 0,
    wicketType: null,
    playerOut: null,
    legal: true,
    label: "1",
    createdAt: "2026-12-26T03:00:00Z",
  };
}

test("offline snapshot persists score and recent balls and never moves cursor from summary", () => {
  const storage = createMemoryStorage();
  const scorecard = { lastSeq: 99, runs: 85, wickets: 2, overs: "10.0" } as MatchScorecard;
  const balls = [makeBall(40), makeBall(41)];

  saveOfflineSnapshot(scorecard, balls, "2026-12-26T03:15:00.000Z", storage);
  const loaded = loadOfflineSnapshot(storage);
  assert.ok(loaded);
  assert.equal(loaded.scorecard?.runs, 85);
  assert.deepEqual(loaded.balls.map((b) => b.seq), [40, 41]);
  assert.equal(loaded.updatedAt, "2026-12-26T03:15:00.000Z");

  // Cursor MUST advance strictly from cached balls (41), never from cached scorecard.lastSeq (99).
  assert.equal(advanceCursorFromBalls(0, loaded.balls), 41);

  // Replaying overlapping balls when back online produces zero duplicates.
  let merged = loaded.balls;
  for (const incoming of [makeBall(41), makeBall(42), makeBall(43)]) {
    merged = mergeBall(merged, incoming).balls;
  }
  assert.deepEqual(merged.map((b) => b.seq), [40, 41, 42, 43]);
});

test("loadOfflineSnapshot ignores corrupt or invalid entries", () => {
  const storage = createMemoryStorage();
  storage.setItem(OFFLINE_CACHE_KEY, "{not-valid-json");
  assert.equal(loadOfflineSnapshot(storage), null);

  storage.setItem(OFFLINE_CACHE_KEY, JSON.stringify({ updatedAt: "", balls: [] }));
  assert.equal(loadOfflineSnapshot(storage), null);
});

test("formatOfflineTimestamp produces a readable non-empty string", () => {
  const out = formatOfflineTimestamp("2026-12-26T03:15:00.000Z");
  assert.ok(out.length > 0);
  assert.equal(formatOfflineTimestamp("invalid"), "invalid");
});

test("service worker policy caches app shell only and excludes API, auth, chat, predictions, ask, and POST", () => {
  const origin = "https://krikbuzz-igqj.onrender.com";

  // App shell GETs are cached (including public SPA routes /privacy and /terms).
  assert.equal(shouldCacheAppShellUrl("/", "GET", origin), true);
  assert.equal(shouldCacheAppShellUrl("/index.html", "GET", origin), true);
  assert.equal(shouldCacheAppShellUrl("/privacy", "GET", origin), true);
  assert.equal(shouldCacheAppShellUrl("/terms", "GET", origin), true);
  assert.equal(shouldCacheAppShellUrl("/manifest.webmanifest", "GET", origin), true);
  assert.equal(shouldCacheAppShellUrl("/icons/icon-192.png", "GET", origin), true);
  assert.equal(shouldCacheAppShellUrl("/assets/index-abc123.js", "GET", origin), true);

  // Never cache auth, chat, predictions, ask, any API route, WS, sw.js, or non-GET requests.
  assert.equal(shouldCacheAppShellUrl("/api/auth/login", "POST", origin), false);
  assert.equal(shouldCacheAppShellUrl("/api/auth/config", "GET", origin), false);
  assert.equal(shouldCacheAppShellUrl("/api/auth/google", "POST", origin), false);
  assert.equal(shouldCacheAppShellUrl("/api/auth/me", "GET", origin), false);
  assert.equal(shouldCacheAppShellUrl("https://accounts.google.com/gsi/client", "GET", origin), false);
  assert.equal(shouldCacheAppShellUrl("/api/matches/demo/chat", "GET", origin), false);
  assert.equal(shouldCacheAppShellUrl("/api/matches/demo/chat", "POST", origin), false);
  assert.equal(shouldCacheAppShellUrl("/api/matches/demo/predictions", "POST", origin), false);
  assert.equal(shouldCacheAppShellUrl("/api/matches/demo/ask", "POST", origin), false);
  assert.equal(shouldCacheAppShellUrl("/api/matches", "GET", origin), false);
  assert.equal(shouldCacheAppShellUrl("/ws?matchId=demo&since=0", "GET", origin), false);
  assert.equal(shouldCacheAppShellUrl("/sw.js", "GET", origin), false);
  assert.equal(shouldCacheAppShellUrl("/", "POST", origin), false);
  assert.equal(shouldCacheAppShellUrl("https://other.example.com/a.js", "GET", origin), false);
});
