import type { LeaderboardEntry } from "../lib/types";

interface TableTabProps {
  entries: LeaderboardEntry[];
  loading: boolean;
  error: string | null;
  currentUserId: number | null;
  onRetry: () => void;
}

export default function TableTab({
  entries,
  loading,
  error,
  currentUserId,
  onRetry,
}: TableTabProps) {
  if (loading && entries.length === 0) {
    return (
      <div className="panel skeleton-stack" aria-busy="true" aria-label="Loading leaderboard">
        <div className="skeleton skeleton-card" />
        <div className="skeleton skeleton-card" />
      </div>
    );
  }

  if (error && entries.length === 0) {
    return (
      <div className="panel empty-state" role="alert">
        <h2>Couldn&apos;t load leaderboard</h2>
        <p>{error}</p>
        <button type="button" className="btn btn-primary" onClick={onRetry}>
          Retry
        </button>
      </div>
    );
  }

  if (entries.length === 0) {
    return (
      <div className="panel empty-state">
        <h2>No scores yet</h2>
        <p>Be the first fan to predict an over and top the table.</p>
        <button type="button" className="btn btn-secondary" onClick={onRetry}>
          Refresh
        </button>
      </div>
    );
  }

  return (
    <section className="panel table-panel" aria-label="Prediction leaderboard">
      <div className="predict-head">
        <h2>Leaderboard</h2>
        <button type="button" className="btn btn-secondary btn-sm" onClick={onRetry}>
          Refresh
        </button>
      </div>
      <div className="table-scroll">
        <table className="lb-table">
          <thead>
            <tr>
              <th scope="col">#</th>
              <th scope="col">Fan</th>
              <th scope="col" className="num">
                Pts
              </th>
              <th scope="col" className="num">
                Picks
              </th>
            </tr>
          </thead>
          <tbody>
            {entries.map((entry) => {
              const isMe = currentUserId !== null && entry.userId === currentUserId;
              return (
                <tr key={entry.userId} className={isMe ? "lb-row-me" : ""}>
                  <td className="num">{entry.rank}</td>
                  <td>
                    {entry.name}
                    {isMe && <span className="you-tag">You</span>}
                  </td>
                  <td className="num lb-points">{entry.points}</td>
                  <td className="num muted-small">
                    {entry.scored}/{entry.predictions}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </section>
  );
}
