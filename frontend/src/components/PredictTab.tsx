import { useState } from "react";
import { ApiError, submitPrediction } from "../lib/api";
import type { Bucket, PredictionWindow, User } from "../lib/types";

interface PredictTabProps {
  matchId: string;
  user: User | null;
  token: string | null;
  openWindow: PredictionWindow | null;
  loading: boolean;
  error: string | null;
  onRetry: () => void;
  onRequestAuth: () => void;
  onPredicted: () => void;
}

const BUCKET_OPTIONS: { value: Bucket; title: string; subtitle: string }[] = [
  { value: "0-5", title: "0–5 runs", subtitle: "Tight over" },
  { value: "6-10", title: "6–10 runs", subtitle: "Steady over" },
  { value: "11+", title: "11+ runs", subtitle: "Big over" },
];

export default function PredictTab({
  matchId,
  user,
  token,
  openWindow,
  loading,
  error,
  onRetry,
  onRequestAuth,
  onPredicted,
}: PredictTabProps) {
  const [selected, setSelected] = useState<Bucket>("6-10");
  const [submitting, setSubmitting] = useState(false);
  const [feedback, setFeedback] = useState<{ kind: "ok" | "error"; text: string } | null>(null);
  const [lastPickedKey, setLastPickedKey] = useState<string | null>(null);

  const windowKey = openWindow
    ? `${openWindow.cycle}-${openWindow.innings}-${openWindow.over}`
    : null;
  const alreadySubmittedThisWindow = windowKey !== null && lastPickedKey === windowKey;
  let submitLabel = `Lock in ${selected}`;
  if (submitting) {
    submitLabel = "Submitting...";
  } else if (alreadySubmittedThisWindow) {
    submitLabel = "Prediction submitted";
  }

  async function handleSubmit() {
    if (!openWindow || !token) return;
    setSubmitting(true);
    setFeedback(null);
    try {
      const saved = await submitPrediction(
        matchId,
        openWindow.innings,
        openWindow.over,
        selected,
        token
      );
      setLastPickedKey(`${saved.cycle}-${saved.innings}-${saved.over}`);
      setFeedback({
        kind: "ok",
        text: `Locked in ${saved.bucket} for Innings ${saved.innings}, Over ${saved.over}.`,
      });
      onPredicted();
    } catch (err) {
      if (err instanceof ApiError) {
        if (err.status === 401) {
          onRequestAuth();
          setFeedback({ kind: "error", text: "Please sign in again to submit your prediction." });
        } else {
          setFeedback({ kind: "error", text: err.message });
          onRetry();
        }
      } else {
        setFeedback({ kind: "error", text: "Network error. Please retry." });
      }
    } finally {
      setSubmitting(false);
    }
  }

  if (loading && !openWindow) {
    return (
      <div className="panel skeleton-stack" aria-busy="true" aria-label="Loading prediction window">
        <div className="skeleton skeleton-score" />
        <div className="skeleton skeleton-card" />
      </div>
    );
  }

  if (error && !openWindow) {
    return (
      <div className="panel empty-state" role="alert">
        <h2>Couldn&apos;t load predictions</h2>
        <p>{error}</p>
        <button type="button" className="btn btn-primary" onClick={onRetry}>
          Retry
        </button>
      </div>
    );
  }

  return (
    <section className="panel predict-panel" aria-label="Predict next over runs">
      <div className="predict-head">
        <h2>Predict next over</h2>
        {openWindow && (
          <span className="window-pill">
            Inn {openWindow.innings} · Over {openWindow.over}
          </span>
        )}
      </div>
      <p className="muted-copy">
        Pick the runs bucket before the first ball (even a wide locks it). Exact: 10 pts ·
        Neighbour: 3 pts.
      </p>

      <div className="bucket-grid" role="radiogroup" aria-label="Runs bucket options">
        {BUCKET_OPTIONS.map((option) => {
          const isSelected = selected === option.value;
          return (
            <button
              key={option.value}
              type="button"
              role="radio"
              aria-checked={isSelected}
              className={`bucket-btn ${isSelected ? "bucket-btn-active" : ""}`}
              onClick={() => setSelected(option.value)}
            >
              <span className="bucket-title">{option.title}</span>
              <span className="bucket-sub">{option.subtitle}</span>
            </button>
          );
        })}
      </div>

      {!user || !token ? (
        <div className="guest-banner">
          <p>Sign in as a fan to lock in your prediction and climb the leaderboard.</p>
          <button type="button" className="btn btn-primary" onClick={onRequestAuth}>
            Sign in to predict
          </button>
        </div>
      ) : (
        <button
          type="button"
          className="btn btn-primary btn-full"
          disabled={submitting || !openWindow || alreadySubmittedThisWindow}
          onClick={handleSubmit}
        >
          {submitLabel}
        </button>
      )}

      {feedback && (
        <p
          className={`feedback feedback-${feedback.kind}`}
          role={feedback.kind === "error" ? "alert" : "status"}
          aria-live="polite"
        >
          {feedback.text}
        </p>
      )}
    </section>
  );
}
