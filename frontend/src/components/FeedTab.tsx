import { formatOverBall, getBallBadge } from "../lib/live";
import type { BallMessage, CommentaryItem } from "../lib/types";

interface FeedTabProps {
  balls: BallMessage[];
  commentaryBySeq: Record<number, CommentaryItem>;
  loading: boolean;
  error: string | null;
  onRetry: () => void;
}

export default function FeedTab({
  balls,
  commentaryBySeq,
  loading,
  error,
  onRetry,
}: FeedTabProps) {
  if (loading && balls.length === 0) {
    return (
      <div className="panel skeleton-stack" aria-busy="true" aria-label="Loading ball feed">
        <div className="skeleton skeleton-card" />
        <div className="skeleton skeleton-card" />
        <div className="skeleton skeleton-card" />
      </div>
    );
  }

  if (error && balls.length === 0) {
    return (
      <div className="panel empty-state" role="alert">
        <h2>Couldn&apos;t load ball feed</h2>
        <p>{error}</p>
        <button type="button" className="btn btn-primary" onClick={onRetry}>
          Retry
        </button>
      </div>
    );
  }

  if (balls.length === 0) {
    return (
      <div className="panel empty-state">
        <h2>No deliveries yet</h2>
        <p>Live balls will appear here automatically as soon as the bowler runs in.</p>
        <button type="button" className="btn btn-secondary" onClick={onRetry}>
          Refresh
        </button>
      </div>
    );
  }

  const newestFirst = [...balls].reverse();

  return (
    <div className="feed-list" aria-label="Ball-by-ball feed">
      {newestFirst.map((ball) => {
        const badge = getBallBadge(ball);
        return (
          <article key={ball.seq} className={`ball-card ball-card-${badge.tone}`}>
            <div className="ball-card-left">
              <span className="over-badge">{formatOverBall(ball)}</span>
              <span className={`chip chip-lg chip-${badge.tone}`}>{badge.short}</span>
            </div>
            <div className="ball-card-body">
              <div className="ball-card-head">
                <span className={`outcome-label outcome-${badge.tone}`}>
                  {badge.textLabel}
                </span>
                <span className="seq-tag">#{ball.seq}</span>
              </div>
              <p className="ball-matchup">
                {ball.bowler} to {ball.striker}
              </p>
              {ball.wicketType && ball.playerOut && (
                <p className="ball-detail">
                  Out: {ball.playerOut} ({ball.wicketType.replace("_", " ")})
                </p>
              )}
              {!ball.legal && (
                <p className="ball-detail">Extra delivery · ball to be re-bowled</p>
              )}
              {commentaryBySeq[ball.seq] && (
                <p className="ball-commentary">{commentaryBySeq[ball.seq].text}</p>
              )}
            </div>
          </article>
        );
      })}
    </div>
  );
}
