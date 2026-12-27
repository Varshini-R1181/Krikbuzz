import assert from "node:assert/strict";
import test from "node:test";
import {
  describeProofLabel,
  formatProofButtonLabel,
  formatProofCapNotice,
  formatProofOver,
} from "../src/lib/proof.ts";
import type { ProofBall } from "../src/lib/types.ts";

test("describeProofLabel returns explicit text for wickets, boundaries, extras, and runs", () => {
  assert.deepEqual(describeProofLabel("W"), { text: "WICKET", tone: "wicket" });
  assert.deepEqual(describeProofLabel("4"), { text: "FOUR (4 runs)", tone: "boundary" });
  assert.deepEqual(describeProofLabel("6"), { text: "SIX (6 runs)", tone: "boundary" });
  assert.deepEqual(describeProofLabel("0"), { text: "Dot ball (0 runs)", tone: "dot" });
  assert.deepEqual(describeProofLabel("1"), { text: "1 run", tone: "run" });
  assert.deepEqual(describeProofLabel("2"), { text: "2 runs", tone: "run" });
  assert.deepEqual(describeProofLabel("Wd"), { text: "Wide (1 extra)", tone: "extra" });
  assert.deepEqual(describeProofLabel("Wd+1"), { text: "Wide + 1", tone: "extra" });
  assert.deepEqual(describeProofLabel("Nb"), { text: "No ball (1 extra)", tone: "extra" });
  assert.deepEqual(describeProofLabel("Nb+4"), { text: "No ball + 4", tone: "extra" });
  assert.deepEqual(describeProofLabel("B2"), { text: "Bye (2)", tone: "extra" });
  assert.deepEqual(describeProofLabel("Lb1"), { text: "Leg bye (1)", tone: "extra" });
});

test("formatProofButtonLabel and formatProofCapNotice format counts accurately", () => {
  assert.equal(formatProofButtonLabel(43, false), "Show proof (43 balls)");
  assert.equal(formatProofButtonLabel(43, true), "Hide proof (43 balls)");
  assert.equal(formatProofButtonLabel(1, false), "Show proof (1 ball)");

  const sampleBall: ProofBall = {
    seq: 10,
    innings: 1,
    over: 2,
    ball_in_over: 3,
    batter: "Aarav Sharma",
    bowler: "Yash Gupta",
    label: "4",
  };
  assert.equal(formatProofOver(sampleBall), "Inn 1 · 2.3");
  assert.equal(
    formatProofCapNotice({ summary: "66 runs from 43 balls", total: 43, balls: [sampleBall] }),
    "Showing latest 1 of 43"
  );
  assert.equal(
    formatProofCapNotice({ summary: "4 runs from 1 ball", total: 1, balls: [sampleBall] }),
    null
  );
});
