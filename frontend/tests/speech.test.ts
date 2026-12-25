import assert from "node:assert/strict";
import test from "node:test";
import {
  extractTranscript,
  getSpeechRecognitionCtor,
  mapSpeechError,
  type SpeechRecognitionLike,
} from "../src/lib/speech.ts";

function FakeRecognition(): SpeechRecognitionLike {
  return {
    lang: "en-IN",
    continuous: false,
    interimResults: false,
    maxAlternatives: 1,
    onresult: null,
    onerror: null,
    onend: null,
    start() {},
    stop() {},
    abort() {},
  };
}

test("getSpeechRecognitionCtor detects standard, webkit, and unsupported browsers", () => {
  const Ctor = FakeRecognition as unknown as new () => SpeechRecognitionLike;
  assert.equal(getSpeechRecognitionCtor({}), null);
  assert.equal(getSpeechRecognitionCtor(undefined), null);
  assert.equal(getSpeechRecognitionCtor({ SpeechRecognition: Ctor }), Ctor);
  assert.equal(getSpeechRecognitionCtor({ webkitSpeechRecognition: Ctor }), Ctor);
});

test("mapSpeechError returns clear messages for permission, no-speech, and network errors", () => {
  assert.match(mapSpeechError("not-allowed"), /permission/i);
  assert.match(mapSpeechError("service-not-allowed"), /permission/i);
  assert.match(mapSpeechError("no-speech"), /no speech/i);
  assert.match(mapSpeechError("network"), /network/i);
  assert.match(mapSpeechError("audio-capture"), /microphone/i);
  assert.equal(mapSpeechError("aborted"), "");
  assert.match(mapSpeechError("something-else"), /voice input failed/i);
});

test("extractTranscript cleans segments, handles empty results, and enforces max length", () => {
  assert.equal(extractTranscript({}), "");
  assert.equal(
    extractTranscript({
      results: [
        { 0: { transcript: "  Who is the " } },
        { 0: { transcript: "top scorer?  " } },
      ],
    }),
    "Who is the top scorer?"
  );
  const long = extractTranscript({ results: [{ 0: { transcript: "a".repeat(350) } }] }, 300);
  assert.equal(long.length, 300);
});
