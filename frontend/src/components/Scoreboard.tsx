import { getShortBallTone } from "../lib/live";
import type { ConnectionStatus, MatchScorecard } from "../lib/types";

interface ScoreboardProps {
  scorecard: MatchScorecard | null;
  loading: boolean;
  error: string | null;
  connectionStatus: ConnectionStatus;
  onRetry: () => void;
}

const STATUS_LABEL: Record<ConnectionStatus, string> = {
  live: "Live",
  reconnecting: "Reconnecting",
  offline: "Offline",
};

export default function Scoreboard({
  scorecard,
  loading,
  error,
  connectionStatus,
  onRetry,
}: ScoreboardProps) {
  return (
    <section className="scoreboard" aria-label="Live scoreboard">
      <div className="scoreboard-top">
        <span className="match-pill">
          {scorecard
            ? `Demo match · replay · Cycle ${scorecard.cycle}`
            : "Demo match · replay"}
        </span>
        <span
          className={`conn-badge conn-${connectionStatus}`}
          aria-live="polite"
        >
          <span className="conn-dot" aria-hidden="true" />
          {STATUS_LABEL[connectionStatus]}
        </span>
      </div>

      {loading && !scorecard && (
        <div className="skeleton-stack" aria-busy="true" aria-label="Loading scorecard">
          <div className="skeleton skeleton-score" />
          <div className="skeleton skeleton-line" />
        </div>
      )}

      {!loading && error && !scorecard && (
        <div className="scoreboard-error" role="alert">
          <p>{error}</p>
          <button type="button" className="btn btn-secondary" onClick={onRetry}>
            Retry
          </button>
        </div>
      )}

      {scorecard && (
        <>
          <div className="score-main" aria-live="polite">
            <div className="team-score">
              <span className="team-code">{scorecard.battingCode}</span>
              <span className="score-digits">
                {scorecard.runs}/{scorecard.wickets}
              </span>
              <span className="overs-text">({scorecard.overs} ov)</span>
            </div>
            <div className="rate-box">
              <span className="rate-label">CRR</span>
              <span className="rate-value">{scorecard.runRate.toFixed(2)}</span>
            </div>
          </div>

          <div className="score-meta">
            <span>
              Inn {scorecard.innings} · {scorecard.battingTeam} vs {scorecard.bowlingCode}
            </span>
            {scorecard.target !== null && (
              <span className="target-pill">Target {scorecard.target}</span>
            )}
          </div>

          {scorecard.result && (
            <p className="result-banner">{scorecard.result}</p>
          )}

          <div className="creases">
            <span className="crease-item">
              <strong className="crease-label">Bat</strong> {scorecard.striker} ·{" "}
              {scorecard.nonStriker}
            </span>
            <span className="crease-item">
              <strong className="crease-label">Bowl</strong> {scorecard.bowler}
            </span>
          </div>

          <div className="last-six" aria-label="Last 6 balls">
            <span className="last-six-label">Last 6</span>
            {scorecard.lastSixBalls.length === 0 ? (
              <span className="muted-small">Waiting for first ball</span>
            ) : (
              <div className="last-six-chips">
                {scorecard.lastSixBalls.map((label, idx) => {
                  const tone = getShortBallTone(label);
                  return (
                    <span
                      key={`${scorecard.lastSeq}-${idx}-${label}`}
                      className={`chip chip-${tone}`}
                    >
                      {label}
                    </span>
                  );
                })}
              </div>
            )}
          </div>
        </>
      )}
    </section>
  );
}
