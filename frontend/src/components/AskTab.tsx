import { FormEvent, useEffect, useRef, useState } from "react";
import { ApiError, askMatch } from "../lib/api";
import {
  describeProofLabel,
  formatProofButtonLabel,
  formatProofCapNotice,
  formatProofOver,
} from "../lib/proof";
import {
  extractTranscript,
  getSpeechRecognitionCtor,
  mapSpeechError,
  MAX_QUESTION_LENGTH,
  type SpeechRecognitionLike,
} from "../lib/speech";
import { getAskMascotState, type AskMascotState } from "../lib/ask-mascot";
import type { AskResponse } from "../lib/types";

interface AskTabProps {
  matchId: string;
  token: string | null;
  onJumpToBall?: (seq: number) => boolean;
}

const SUGGESTIONS = [
  "Who is the top scorer?",
  "Who is the best bowler?",
  "What is the current score?",
  "What happened in the last over?",
];

function AskMascot({ state }: { state: AskMascotState }) {
  return (
    <svg
      className={`ask-mascot ask-mascot--${state}`}
      viewBox="0 0 128 128"
      aria-hidden="true"
      focusable="false"
    >
      <path className="mascot-shadow" d="M22 116c7-8 77-8 84 0v4H22z" />
      <path className="mascot-arm mascot-arm-left" d="M36 76 23 88l9 9 14-12" />
      <path className="mascot-arm mascot-arm-right" d="m92 76 13 12-9 9-14-12" />
      <path className="mascot-body" d="M38 72c7-8 45-8 52 0l7 34H31z" />
      <path className="mascot-shirt-mark" d="m64 79 5 7-5 9-5-9z" />
      <path className="mascot-leg" d="m48 103-3 12h12l3-12m13 0 3 12h12l-3-12" />
      <path className="mascot-face" d="M34 39c0-18 12-29 30-29s30 11 30 29v18c0 18-12 30-30 30S34 75 34 57z" />
      <path className="mascot-cap" d="M30 34c2-20 15-30 34-30s32 10 34 30l-9 6H39z" />
      <path className="mascot-cap-brim" d="M36 35c14-7 42-7 58 0-3 6-10 9-19 8H52c-8 0-13-3-16-8" />
      <path className="mascot-eye" d="M49 51v5m30-5v5" />
      <path className="mascot-mouth" d="M54 69q10 9 20 0" />
      <path className="mascot-mouth-open" d="M55 67q9 14 18 0-2 12-9 12t-9-12" />
      <path className="mascot-listen-wave" d="M101 42q10 10 0 20m7-26q15 16 0 32" />
      <path className="mascot-think-mark" d="M103 43c0-6 11-7 11 0 0 5-6 5-6 10m0 6v1" />
      <path className="mascot-unsure-mark" d="M102 44c0-7 13-7 13 0 0 5-7 6-7 12m0 6v1" />
      <path className="mascot-refusal-mark" d="m101 44 14 14m0-14-14 14" />
      <path className="mascot-sparkle" d="m108 34 2-6 2 6 6 2-6 2-2 6-2-6-6-2z" />
    </svg>
  );
}

export default function AskTab({ matchId, token, onJumpToBall }: AskTabProps) {
  const [question, setQuestion] = useState("");
  const [asking, setAsking] = useState(false);
  const [listening, setListening] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [history, setHistory] = useState<{ id: number; question: string; response: AskResponse }[]>([]);
  const nextHistoryIdRef = useRef(1);
  const [announcement, setAnnouncement] = useState<{ id: number; text: string } | null>(null);
  const [proofExpanded, setProofExpanded] = useState(false);
  const [missingBallSeq, setMissingBallSeq] = useState<number | null>(null);

  const [speechSupported] = useState(() => getSpeechRecognitionCtor() !== null);
  const recognitionRef = useRef<SpeechRecognitionLike | null>(null);
  const inputRef = useRef<HTMLInputElement | null>(null);

  useEffect(() => {
    return () => {
      recognitionRef.current?.abort();
      recognitionRef.current = null;
    };
  }, []);

  function toggleVoiceInput() {
    if (listening) {
      recognitionRef.current?.stop();
      return;
    }

    const Ctor = getSpeechRecognitionCtor();
    if (!Ctor) return;

    setError(null);
    const recognition = new Ctor();
    recognition.lang = "en-IN";
    recognition.continuous = false;
    recognition.interimResults = false;
    recognition.maxAlternatives = 1;

    recognition.onresult = (event) => {
      const transcript = extractTranscript(event, MAX_QUESTION_LENGTH);
      if (transcript) {
        // Put transcript in the input box so the user can review/edit before sending.
        setQuestion(transcript);
        inputRef.current?.focus();
      } else {
        setError(mapSpeechError("no-speech"));
      }
    };

    recognition.onerror = (event) => {
      const message = mapSpeechError(event.error);
      if (message) {
        setError(message);
      }
    };

    recognition.onend = () => {
      setListening(false);
      recognitionRef.current = null;
    };

    recognitionRef.current = recognition;
    try {
      setListening(true);
      recognition.start();
    } catch {
      setListening(false);
      recognitionRef.current = null;
      setError(mapSpeechError("default"));
    }
  }

  async function submitQuestion(text: string) {
    const cleaned = text.trim();
    if (!cleaned) {
      setError("Please type a question about the match.");
      return;
    }
    setAsking(true);
    setError(null);
    // Clear previous proof state immediately when a new question (typed or voice) is sent.
    setProofExpanded(false);
    setMissingBallSeq(null);
    try {
      const response = await askMatch(matchId, cleaned, token);
      setAnnouncement((previous) => ({
        id: (previous?.id ?? 0) + 1,
        text: response.answer,
      }));
      const entryId = nextHistoryIdRef.current++;
      setHistory((prev) => {
        const clearedPrev = prev.map((item) => ({
          ...item,
          response: { ...item.response, proof: undefined },
        }));
        return [{ id: entryId, question: cleaned, response }, ...clearedPrev].slice(0, 10);
      });
      setQuestion("");
    } catch (err) {
      if (err instanceof ApiError) {
        setError(err.message);
      } else {
        setError("Network error. Please retry.");
      }
    } finally {
      setAsking(false);
    }
  }

  function handleSubmit(event: FormEvent) {
    event.preventDefault();
    void submitQuestion(question);
  }

  const latestResponse = history[0]?.response ?? null;
  const mascotState = getAskMascotState({ asking, listening, error, response: latestResponse });

  return (
    <section className="panel ask-panel" aria-label="Ask the match">
      <div className="sr-only" role="status" aria-live="polite" aria-atomic="true">
        {announcement && <span key={announcement.id}>{announcement.text}</span>}
      </div>
      <div className="predict-head">
        <h2>Ask the match</h2>
        <span className="muted-small">Grounded stats only</span>
      </div>
      <p className="muted-copy">
        Answers are computed directly from stored balls — tap Show proof to inspect the deliveries used.
      </p>

      <div className={`ask-mascot-stage ask-mascot-stage--${mascotState}`}>
        <AskMascot state={mascotState} />
        {latestResponse && !asking && !error && (
          <div className="ask-speech-bubble">{latestResponse.answer}</div>
        )}
      </div>

      <div className="suggestion-grid" aria-label="Example questions">
        {SUGGESTIONS.map((item) => (
          <button
            key={item}
            type="button"
            className="suggestion-btn"
            disabled={asking}
            onClick={() => void submitQuestion(item)}
          >
            {item}
          </button>
        ))}
      </div>

      <form onSubmit={handleSubmit} className="chat-form">
        <label className="sr-only" htmlFor="ask-input">
          Ask a match question
        </label>
        <input
          ref={inputRef}
          id="ask-input"
          type="text"
          value={question}
          maxLength={MAX_QUESTION_LENGTH}
          onChange={(e) => setQuestion(e.target.value)}
          placeholder="Ask about score, run rate, top scorer..."
          disabled={asking}
        />
        {speechSupported && (
          <button
            type="button"
            className={`btn btn-secondary btn-icon mic-btn ${listening ? "mic-btn-active" : ""}`}
            aria-label={listening ? "Stop voice input" : "Ask by voice"}
            aria-pressed={listening}
            disabled={asking}
            onClick={toggleVoiceInput}
            title={listening ? "Stop listening" : "Speak your question"}
          >
            <svg
              width="20"
              height="20"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth="2"
              strokeLinecap="round"
              strokeLinejoin="round"
              aria-hidden="true"
            >
              <rect x="9" y="2" width="6" height="12" rx="3" />
              <path d="M5 10a7 7 0 0 0 14 0" />
              <line x1="12" y1="17" x2="12" y2="22" />
              <line x1="8" y1="22" x2="16" y2="22" />
            </svg>
          </button>
        )}
        <button type="submit" className="btn btn-primary" disabled={asking || !question.trim()}>
          {asking ? "..." : "Ask"}
        </button>
      </form>

      {listening && (
        <p className="listening-status" role="status" aria-live="polite">
          <span className="listening-dot" aria-hidden="true" />
          Listening... speak your question, then review it before sending.
        </p>
      )}

      {error && (
        <p className="feedback feedback-error" role="alert">
          {error}
        </p>
      )}

      {history.length === 0 ? (
        <p className="muted-copy chat-empty">Try one of the questions above to get started.</p>
      ) : (
        <div className="ask-history">
          {history.map((entry, idx) => {
            const proof = idx === 0 ? entry.response.proof : undefined;
            const capNotice = proof ? formatProofCapNotice(proof) : null;
            const panelId = `proof-panel-${idx}`;
            return (
              <article key={entry.id} className="ask-card">
                <p className="ask-q">{entry.question}</p>
                {idx > 0 && <p className="ask-a">{entry.response.answer}</p>}
                {proof && proof.balls.length > 0 && (
                  <div className="proof-block">
                    <button
                      type="button"
                      className="btn btn-secondary proof-toggle"
                      aria-expanded={proofExpanded}
                      aria-controls={panelId}
                      onClick={() => {
                        setProofExpanded((prev) => !prev);
                        setMissingBallSeq(null);
                      }}
                    >
                      <span>{formatProofButtonLabel(proof.total, proofExpanded)}</span>
                      <span className="proof-chevron" aria-hidden="true">
                        {proofExpanded ? "▲" : "▼"}
                      </span>
                    </button>

                    {proofExpanded && (
                      <div id={panelId} className="proof-panel">
                        <p className="proof-summary">{proof.summary}</p>
                        {capNotice && <p className="proof-cap-note">{capNotice}</p>}
                        <ul className="proof-list" aria-label="Proof deliveries">
                          {proof.balls.map((ball) => {
                            const outcome = describeProofLabel(ball.label);
                            const isMissing = missingBallSeq === ball.seq;
                            return (
                              <li key={ball.seq} className="proof-item">
                                <button
                                  type="button"
                                  className={`proof-row proof-row-${outcome.tone}`}
                                  onClick={() => {
                                    if (!onJumpToBall) return;
                                    const found = onJumpToBall(ball.seq);
                                    setMissingBallSeq(found ? null : ball.seq);
                                  }}
                                >
                                  <span className="proof-row-top">
                                    <span className="proof-over">{formatProofOver(ball)}</span>
                                    <span className={`proof-outcome outcome-${outcome.tone}`}>
                                      {outcome.text}
                                    </span>
                                  </span>
                                  <span className="proof-matchup">
                                    {ball.bowler} to {ball.batter}
                                  </span>
                                </button>
                                {isMissing && (
                                  <p className="proof-missing-note" role="status">
                                    This ball is older than the currently loaded feed.
                                  </p>
                                )}
                              </li>
                            );
                          })}
                        </ul>
                      </div>
                    )}
                  </div>
                )}
              </article>
            );
          })}
        </div>
      )}
    </section>
  );
}
