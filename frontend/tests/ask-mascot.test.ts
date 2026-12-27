import assert from "node:assert/strict";
import test from "node:test";
import { getAskMascotState } from "../src/lib/ask-mascot.ts";

test("Ask mascot follows voice and request activity", () => {
  assert.equal(
    getAskMascotState({ listening: true, asking: false, error: null, response: null }),
    "listening",
  );
  assert.equal(
    getAskMascotState({ listening: false, asking: true, error: null, response: null }),
    "thinking",
  );
});

test("Ask mascot distinguishes grounded answers, empty evidence, and refusals", () => {
  assert.equal(
    getAskMascotState({
      listening: false,
      asking: false,
      error: null,
      response: { answer: "The score is 12/1.", evidence: [6] },
    }),
    "answering",
  );
  assert.equal(
    getAskMascotState({
      listening: false,
      asking: false,
      error: null,
      response: { answer: "No deliveries have been bowled yet.", evidence: [] },
    }),
    "unsure",
  );
  assert.equal(
    getAskMascotState({
      listening: false,
      asking: false,
      error: null,
      response: {
        answer: "I can only answer questions about the current match data.",
        evidence: [],
      },
    }),
    "refusal",
  );
});

test("Ask mascot uses idle before a question and unsure for request errors", () => {
  assert.equal(
    getAskMascotState({ listening: false, asking: false, error: null, response: null }),
    "idle",
  );
  assert.equal(
    getAskMascotState({ listening: false, asking: false, error: "Network error", response: null }),
    "unsure",
  );
});
