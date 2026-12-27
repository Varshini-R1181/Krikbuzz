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

export default function AskTab({ matchId, token, onJumpToBall }: AskTabProps) {
  const [question, setQuestion] = useState("");
  const [asking, setAsking] = useState(false);
  const [listening, setListening] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [history, setHistory] = useState<{ question: string; response: AskResponse }[]>([]);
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
      setHistory((prev) => {
        const clearedPrev = prev.map((item) => ({
          ...item,
          response: { ...item.response, proof: undefined },
        }));
        return [{ question: cleaned, response }, ...clearedPrev].slice(0, 10);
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

  return (
    <section className="panel ask-panel" aria-label="Ask the match">
      <div className="predict-head">
        <h2>Ask the match</h2>
        <span className="muted-small">Grounded stats only</span>
      </div>
      <p className="muted-copy">
        Answers are computed directly from stored balls — tap Show proof to inspect the deliveries used.
      </p>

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
        <div className="ask-history" aria-live="polite">
          {history.map((entry, idx) => {
            const proof = idx === 0 ? entry.response.proof : undefined;
            const capNotice = proof ? formatProofCapNotice(proof) : null;
            const panelId = `proof-panel-${idx}`;
            return (
              <article key={`${idx}-${entry.question}`} className="ask-card">
                <p className="ask-q">{entry.question}</p>
                <p className="ask-a">{entry.response.answer}</p>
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
