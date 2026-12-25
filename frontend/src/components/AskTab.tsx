import { FormEvent, useState } from "react";
import { ApiError, askMatch } from "../lib/api";
import type { AskResponse } from "../lib/types";

interface AskTabProps {
  matchId: string;
  token: string | null;
}

const SUGGESTIONS = [
  "Who is the top scorer?",
  "Who is the best bowler?",
  "What is the current score?",
  "What happened in the last over?",
];

export default function AskTab({ matchId, token }: AskTabProps) {
  const [question, setQuestion] = useState("");
  const [asking, setAsking] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [history, setHistory] = useState<{ question: string; response: AskResponse }[]>([]);

  async function submitQuestion(text: string) {
    const cleaned = text.trim();
    if (!cleaned) {
      setError("Please type a question about the match.");
      return;
    }
    setAsking(true);
    setError(null);
    try {
      const response = await askMatch(matchId, cleaned, token);
      setHistory((prev) => [{ question: cleaned, response }, ...prev].slice(0, 10));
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
        Answers are computed directly from stored balls with supporting sequence numbers.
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
          id="ask-input"
          type="text"
          value={question}
          maxLength={300}
          onChange={(e) => setQuestion(e.target.value)}
          placeholder="Ask about score, run rate, top scorer..."
          disabled={asking}
        />
        <button type="submit" className="btn btn-primary" disabled={asking || !question.trim()}>
          {asking ? "..." : "Ask"}
        </button>
      </form>

      {error && (
        <p className="feedback feedback-error" role="alert">
          {error}
        </p>
      )}

      {history.length === 0 ? (
        <p className="muted-copy chat-empty">Try one of the questions above to get started.</p>
      ) : (
        <div className="ask-history" aria-live="polite">
          {history.map((entry, idx) => (
            <article key={`${idx}-${entry.question}`} className="ask-card">
              <p className="ask-q">{entry.question}</p>
              <p className="ask-a">{entry.response.answer}</p>
              {entry.response.evidence.length > 0 && (
                <p className="ask-evidence">
                  Balls: {entry.response.evidence.map((seq) => `#${seq}`).join(", ")}
                </p>
              )}
            </article>
          ))}
        </div>
      )}
    </section>
  );
}
