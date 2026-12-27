import assert from "node:assert/strict";
import test from "node:test";
import { resolveRoute, routePath } from "../src/lib/routes.ts";

test("resolveRoute maps /privacy and /terms cleanly and defaults to match", () => {
  assert.equal(resolveRoute("/"), "match");
  assert.equal(resolveRoute("/privacy"), "privacy");
  assert.equal(resolveRoute("/privacy/"), "privacy");
  assert.equal(resolveRoute("/PRIVACY"), "privacy");
  assert.equal(resolveRoute("/terms"), "terms");
  assert.equal(resolveRoute("/terms/"), "terms");
  assert.equal(resolveRoute("/Terms"), "terms");
  assert.equal(resolveRoute("/matches/demo"), "match");
  assert.equal(resolveRoute("/unknown"), "match");
});

test("routePath returns canonical public paths", () => {
  assert.equal(routePath("match"), "/");
  assert.equal(routePath("privacy"), "/privacy");
  assert.equal(routePath("terms"), "/terms");
});
