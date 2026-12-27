import assert from "node:assert/strict";
import test from "node:test";
import {
  claimIntroForSession,
  getIntroDuration,
  INTRO_SESSION_KEY,
  REDUCED_INTRO_DURATION_MS,
  STANDARD_INTRO_DURATION_MS,
  type SessionStorageLike,
} from "../src/lib/intro.ts";

function createSessionStorage(): SessionStorageLike {
  const items = new Map<string, string>();
  return {
    getItem: (key) => items.get(key) ?? null,
    setItem: (key, value) => {
      items.set(key, value);
    },
  };
}

test("opening transition claims its session once without blocking when storage is unavailable", () => {
  const storage = createSessionStorage();
  assert.equal(claimIntroForSession(storage), true);
  assert.equal(storage.getItem(INTRO_SESSION_KEY), "1");
  assert.equal(claimIntroForSession(storage), false);
  assert.equal(claimIntroForSession(null), false);

  const unavailable: SessionStorageLike = {
    getItem: () => {
      throw new Error("Storage unavailable");
    },
    setItem() {},
  };
  assert.equal(claimIntroForSession(unavailable), false);
});

test("opening transition stays below 1.8 seconds and shortens for reduced motion", () => {
  assert.equal(getIntroDuration(false), STANDARD_INTRO_DURATION_MS);
  assert.ok(STANDARD_INTRO_DURATION_MS < 1800);
  assert.equal(getIntroDuration(true), REDUCED_INTRO_DURATION_MS);
  assert.ok(REDUCED_INTRO_DURATION_MS < STANDARD_INTRO_DURATION_MS);
});
