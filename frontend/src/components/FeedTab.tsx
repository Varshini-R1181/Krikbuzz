import { useEffect } from "react";
import { cleanCommentaryPunctuation, formatOverBall, getBallBadge } from "../lib/live";
import type { BallMessage, CommentaryItem, InningsSummary } from "../lib/types";

interface FeedTabProps {
  balls: BallMessage[];
  commentaryBySeq: Record<number, CommentaryItem>;
  summaries: InningsSummary[];
  loading: boolean;
  error: string | null;
  highlightedSeq?: number | null;
  onRetry: () => void;
}

export default function FeedTab({
  balls,
  commentaryBySeq,
  summaries,
  loading,
  error,
  highlightedSeq = null,
  onRetry,
}: FeedTabProps) {
  useEffect(() => {
    if (highlightedSeq === null) return;
    const el = document.querySelector<HTMLElement>(`[data-ball-seq="${highlightedSeq}"]`);
    if (!el) return;
    const reduceMotion =
      typeof window !== "undefined" &&
      window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
    el.scrollIntoView({ behavior: reduceMotion ? "auto" : "smooth", block: "center" });
  }, [highlightedSeq]);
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
  const minBallSeq = balls.length > 0 ? balls[0].seq : 0;
  const maxBallSeq = balls.length > 0 ? balls[balls.length - 1].seq : 0;

  // Group summaries by their matching ball `afterSeq`, keeping only summaries in the visible feed range
  // (plus the most recent summary when newer than the feed tail).
  const summariesByAfterSeq = new Map<number, InningsSummary[]>();
  const pinnedTopSummaries: InningsSummary[] = [];

  for (const summary of summaries) {
    if (summary.afterSeq > maxBallSeq) {
      pinnedTopSummaries.push(summary);
    } else if (summary.afterSeq >= minBallSeq) {
      const list = summariesByAfterSeq.get(summary.afterSeq) ?? [];
      list.push(summary);
      summariesByAfterSeq.set(summary.afterSeq, list);
    }
  }
  pinnedTopSummaries.sort((a, b) => b.afterSeq - a.afterSeq);

  function renderSummaryCard(summary: InningsSummary) {
    return (
      <article
        key={`summary-${summary.cycle}-${summary.innings}`}
        className="summary-card"
        aria-label={`Innings ${summary.innings} summary`}
      >
        <div className="summary-head">
          <span className="summary-badge">
            Innings {summary.innings} Summary · Cycle {summary.cycle}
          </span>
          <span className="muted-small">3 Highlights</span>
        </div>
        <h3 className="summary-headline">{summary.headline}</h3>
        <ul className="summary-highlights">
          {summary.highlights.map((item) => (
            <li key={`${summary.cycle}-${summary.innings}-${item}`}>{item}</li>
          ))}
        </ul>
      </article>
    );
  }

  return (
    <section className="feed-section" aria-label="Ball-by-ball feed">
      <div className="feed-section-heading">
        <div>
          <span className="section-kicker">DELIVERY BY DELIVERY</span>
          <h2>Match feed</h2>
        </div>
        <span className="feed-count">{balls.length} recent</span>
      </div>
      <div className="feed-list">
        {pinnedTopSummaries.map(renderSummaryCard)}
        {newestFirst.map((ball) => {
          const badge = getBallBadge(ball);
          const attachedSummaries = summariesByAfterSeq.get(ball.seq) ?? [];
          const totalRuns = ball.runsBat + ball.extraRuns;
          return (
            <div key={ball.seq} className="feed-entry">
              {attachedSummaries.map(renderSummaryCard)}
              <article
                data-ball-seq={ball.seq}
                className={`ball-card ball-card-${badge.tone}${
                  highlightedSeq === ball.seq ? " ball-card-highlighted" : ""
                }`}
              >
                <div className="ball-card-left">
                  <span className="over-badge">{formatOverBall(ball)}</span>
                  <span className={`chip chip-lg chip-${badge.tone}`}>{badge.short}</span>
                </div>
                <div className="ball-card-body">
                  <div className="ball-card-head">
                    <span className={`outcome-label outcome-${badge.tone}`}>
                      {badge.textLabel}
                    </span>
                    <span className="ball-runs" aria-label={`${totalRuns} team runs on delivery`}>
                      +{totalRuns}
                    </span>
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
                    <p className="ball-commentary">
                      {cleanCommentaryPunctuation(commentaryBySeq[ball.seq].text)}
                    </p>
                  )}
                </div>
              </article>
            </div>
          );
        })}
      </div>
    </section>
  );
}
