import { getChaseFigures, getShortBallTone } from "../lib/live";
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
  const chase = scorecard ? getChaseFigures(scorecard) : null;

  return (
    <section className="scoreboard" aria-label="Live scoreboard">
      <div className="scoreboard-top">
        <span className="match-pill">
          {scorecard
            ? `Demo match · Cycle ${scorecard.cycle}`
            : "Demo match"}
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
              <div className="score-stack">
                <span className="score-digits">
                  {scorecard.runs}<span className="score-divider">/</span>{scorecard.wickets}
                </span>
                <span className="overs-text">{scorecard.overs} overs</span>
              </div>
            </div>
            <div className="score-metrics">
              <div className="rate-box">
                <span className="rate-label">Run rate</span>
                <span className="rate-value">{scorecard.runRate.toFixed(2)}</span>
              </div>
              {chase && (
                <div className="rate-box required-rate">
                  <span className="rate-label">Required</span>
                  <span className="rate-value">
                    {chase.requiredRunRate === null
                      ? "—"
                      : chase.requiredRunRate.toFixed(2)}
                  </span>
                </div>
              )}
            </div>
          </div>

          <div className="score-meta">
            <span className="innings-label">
              Innings {scorecard.innings} <span aria-hidden="true">·</span>{" "}
              {scorecard.battingTeam} vs {scorecard.bowlingCode}
            </span>
            {scorecard.target !== null && <span className="target-pill">Target {scorecard.target}</span>}
          </div>

          {chase && (
            <p className="chase-line" aria-label="Chase requirements">
              {chase.runsNeeded === 0 ? (
                <strong>Target reached</strong>
              ) : (
                <>
                  <strong>{chase.runsNeeded} needed</strong>
                  <span>from {chase.ballsRemaining} balls</span>
                </>
              )}
            </p>
          )}

          <div
            className="innings-progress"
            role="progressbar"
            aria-label="Innings progress"
            aria-valuemin={0}
            aria-valuemax={120}
            aria-valuenow={Math.min(120, scorecard.legalBalls)}
          >
            <span style={{ width: `${Math.min(100, (scorecard.legalBalls / 120) * 100)}%` }} />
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

          <div className="last-six" aria-label="Recent deliveries">
            <span className="last-six-label">Recent balls</span>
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
