import { FormEvent, useState } from "react";
import { ApiError, postChat } from "../lib/api";
import type { ChatMessage, User } from "../lib/types";

interface ChatTabProps {
  matchId: string;
  messages: ChatMessage[];
  loading: boolean;
  error: string | null;
  user: User | null;
  token: string | null;
  onRetry: () => void;
  onRequestAuth: () => void;
  onMessageSent: (msg: ChatMessage) => void;
}

const MAX_LEN = 500;

export default function ChatTab({
  matchId,
  messages,
  loading,
  error,
  user,
  token,
  onRetry,
  onRequestAuth,
  onMessageSent,
}: ChatTabProps) {
  const [text, setText] = useState("");
  const [sending, setSending] = useState(false);
  const [feedback, setFeedback] = useState<string | null>(null);

  async function handleSubmit(event: FormEvent) {
    event.preventDefault();
    if (!token) return;
    const trimmed = text.trim();
    if (!trimmed) {
      setFeedback("Enter a message before sending.");
      return;
    }

    setSending(true);
    setFeedback(null);
    try {
      const saved = await postChat(matchId, trimmed, token);
      setText("");
      onMessageSent(saved);
    } catch (err) {
      if (err instanceof ApiError) {
        if (err.status === 401) {
          onRequestAuth();
          setFeedback("Please sign in again to send messages.");
        } else {
          setFeedback(err.message);
        }
      } else {
        setFeedback("Network error. Please retry.");
      }
    } finally {
      setSending(false);
    }
  }

  return (
    <section className="panel chat-panel" aria-label="Fan chat">
      <div className="predict-head">
        <h2>Fan chat</h2>
        <span className="muted-small">5 msgs / 10s · moderated</span>
      </div>

      {loading && messages.length === 0 && (
        <div className="skeleton-stack" aria-busy="true" aria-label="Loading chat">
          <div className="skeleton skeleton-card" />
          <div className="skeleton skeleton-card" />
        </div>
      )}

      {!loading && error && messages.length === 0 && (
        <div className="empty-state" role="alert">
          <p>{error}</p>
          <button type="button" className="btn btn-secondary" onClick={onRetry}>
            Retry
          </button>
        </div>
      )}

      {!loading && !error && messages.length === 0 && (
        <p className="muted-copy chat-empty">No messages yet. Say hello to fellow fans!</p>
      )}

      {messages.length > 0 && (
        <ul className="chat-list" aria-live="polite">
          {messages.map((msg) => {
            const isMe = user !== null && msg.userId === user.id;
            return (
              <li key={msg.id} className={`chat-item ${isMe ? "chat-item-me" : ""}`}>
                <div className="chat-meta">
                  <strong>{msg.userName}</strong>
                  {isMe && <span className="you-tag">You</span>}
                </div>
                <p className="chat-text">{msg.text}</p>
              </li>
            );
          })}
        </ul>
      )}

      {!user || !token ? (
        <div className="guest-banner">
          <p>Guests can read live chat. Sign in to join the conversation.</p>
          <button type="button" className="btn btn-primary" onClick={onRequestAuth}>
            Sign in to chat
          </button>
        </div>
      ) : (
        <form onSubmit={handleSubmit} className="chat-form">
          <label className="sr-only" htmlFor="chat-input">
            Chat message
          </label>
          <input
            id="chat-input"
            type="text"
            value={text}
            maxLength={MAX_LEN}
            onChange={(e) => setText(e.target.value)}
            placeholder="Write a message..."
            disabled={sending}
          />
          <button type="submit" className="btn btn-primary" disabled={sending || !text.trim()}>
            {sending ? "..." : "Send"}
          </button>
        </form>
      )}

      {text.length >= 400 && (
        <span className="muted-small char-count">
          {text.length}/{MAX_LEN}
        </span>
      )}

      {feedback && (
        <p className="feedback feedback-error" role="alert">
          {feedback}
        </p>
      )}
    </section>
  );
}
