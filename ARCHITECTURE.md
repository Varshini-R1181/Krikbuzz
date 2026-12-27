# Krikbuzz Live Architecture

This document describes the implementation in this repository. It is not a
claim that every feature has been verified on the live deployment; see
[`docs/test-report.md`](docs/test-report.md) for evidence and gaps.

## Runtime and data flow

The Docker image builds the React/Vite SPA and serves its static output from
FastAPI. The production command uses one Uvicorn worker. FastAPI's lifespan
creates the async SQLAlchemy engine, WebSocket hub, simulator, commentary and
summary workers, mailer, and process-local rate limiters.

```mermaid
flowchart LR
  Browser["React + Vite SPA"]
  API["FastAPI routes"]
  DB["SQLAlchemy async DB<br/>SQLite local / Postgres production"]
  Sim["T20 simulator"]
  Hub["In-process WebSocket hub<br/>bounded per-client queues"]
  Redis["Optional Redis pub/sub<br/>when REDIS_URL is set"]
  Comment["Commentary worker"]
  Summary["Innings-summary worker"]
  Ask["Ask engine"]
  LLM["LLM adapter<br/>Groq / Gemini"]
  Mail["Optional password-reset mail<br/>Brevo HTTPS API / SMTP"]

  Browser -->|"REST: auth, match, prediction, chat, Ask"| API
  Browser <-->|"/ws?matchId=demo&since=seq"| Hub
  Hub <-->|"optional cross-instance fan-out"| Redis
  API <--> DB
  Sim -->|"persist sequenced ball"| DB
  Sim -->|"non-blocking ball broadcast"| Hub
  Sim -->|"enqueue after ball commit"| Comment
  Sim -->|"enqueue at innings end"| Summary
  Comment -->|"validated generated text or template"| LLM
  Comment --> DB
  Comment --> Hub
  Summary -->|"phrase code-selected facts"| LLM
  Summary --> DB
  Summary --> Hub
  API --> Ask
  Ask -->|"intent classification only"| LLM
  Ask -->|"query stored balls; compute facts"| DB
  API -->|"password reset message"| Mail
```

## Data model

There is no database `matches` table: the `demo` match and its teams are
defined in application code, while deliveries and user activity are stored.
SQLAlchemy metadata creates missing tables during startup.

| Table | Stored data and important constraints |
|---|---|
| `users` | Unique email, bcrypt password hash or Google-account sentinel, name, and `fan`/`admin` role. Signup always creates a fan; admin seeding reads private environment variables. |
| `password_reset_tokens` | User ID, unique SHA-256 token hash, integer expiry and optional used timestamp. The random token itself is sent only by email and is not stored. User deletion cascades to reset tokens. |
| `balls` | Globally increasing sequence, match/cycle/innings/over/delivery, batter/bowler, runs, extras, wicket and legal-ball fields. Indexed by match and sequence. The last 12 demo cycles are retained; sequence values do not reset. |
| `commentary` | One persisted text/source (`llm` or `template`) per ball sequence; deleting a referenced ball cascades to its commentary. |
| `commentary_cache` | Reusable text/source keyed by ball/script content signature. |
| `innings_summaries` | One summary per match/cycle/innings, with `after_seq`, content key, headline, three highlights and source. |
| `predictions` | User, match, cycle, innings, over, bucket and nullable score. A unique constraint prevents multiple predictions by the same user for the same over. |
| `chat` | Match, user, text and creation time. |

## Replay and reconnect

1. The browser keeps its cursor from ball messages it actually receives. It
   ignores duplicates and non-ball WebSocket events, and reconnects with
   exponential backoff plus jitter using `/ws?matchId=demo&since=<lastSeq>`.
2. The server validates the cursor and connection limits, accepts the socket,
   and registers it with the in-process hub in buffering mode **before** its
   first asynchronous database read.
3. The server queries retained balls with `seq > since`, in order. If the
   cursor predates retained history it sends a `resync/stale_since` control
   event; the client reloads the current REST snapshot.
4. Replayed balls are queued with bounded backpressure. The hub then switches
   to live mode and flushes buffered broadcasts, dropping ball sequences that
   were already sent during replay.
5. Each socket has a bounded queue and sender task. A full queue or send
   timeout disconnects that client; it must reconnect and replay from its
   received cursor.

This prevents replay/live overlap from creating gaps or duplicates within one
process, while isolating slow clients. When `REDIS_URL` is unset, the hub
operates purely in local memory with no Redis objects created. When `REDIS_URL`
is set, `RedisPubSubBridge` (`backend/app/redis_hub.py`) fans out hub events
across instances (secondary instances run with `ENABLE_SIMULATOR=false`):

- Publishing uses a bounded `asyncio.Queue` and background task so Redis
  outages or slowness never block or stop the simulator or local delivery.
- Envelopes include `origin` (per-process ID) and `eventId` so self-echoes
  and duplicate deliveries are skipped via a bounded `OrderedDict`.
- On reconnect after a Redis disconnect (or when a ball `seq` gap is seen),
  missed balls are queried from the database (`get_match_balls_since`) and
  fanned out locally in ascending order through `broadcast_local()`.

## Authentication, password reset, and authorization

Password signup/login use bcrypt hashes and signed bearer JWTs. Admin-only
simulation is guarded server-side; signup cannot select a role. Google
sign-in, when configured, verifies ID tokens server-side and creates fan
accounts.

Password recovery is a separate email-verification flow:

- `POST /api/auth/password-reset/request` returns the same generic response
  for known and unknown addresses when delivery succeeds. Requests are limited
  to 10 per IP and 3 per normalized email per 15 minutes.
- For a known account, the service generates a 32-byte random URL-safe token,
  stores only its SHA-256 hash, expires it after 30 minutes, and sends the raw
  token via the configured mail transport. A new request invalidates earlier
  reset tokens for that account.
- `POST /api/auth/password-reset/confirm` claims an unexpired unused token with
  a conditional database update before replacing the bcrypt hash. That makes
  token consumption single-use under concurrent confirmation requests. Token
  attempts are limited to 10 per IP per 15 minutes.
- Mailer selection (`build_password_reset_mailer`): when `BREVO_API_KEY` is set,
  the server uses `BrevoMailer`, which sends a `POST` request to
  `https://api.brevo.com/v3/smtp/email` over HTTPS (port 443) with the key in
  the `api-key` header and the sender parsed from `BREVO_FROM` (falling back to
  `SMTP_FROM`) and `BREVO_FROM_NAME`. When `BREVO_API_KEY` is unset, it uses
  `SMTPMailer` with `SMTP_SSL` (implicit TLS) on port `465` and `STARTTLS` on
  other ports.
- When the active mailer is missing required settings or sending fails, the
  endpoint logs only missing setting names or the exception class name (never
  credentials or reset tokens) and returns HTTP `503`; it does not report that
  an email was sent.
- Email sending runs in a worker thread (`asyncio.to_thread`) with no durable
  mail outbox or retry worker. A delivery failure removes the just-created
  reset token and returns `503`; configuration is checked before account
  lookup so unconfigured mail does not reveal whether an address exists.

The access JWTs are stateless. A password reset does not revoke already issued
JWTs; they remain usable until their configured expiry (`JWT_EXPIRE_MINUTES`,
1440 by default). This is a known limitation.

## AI boundaries

- **Commentary:** the simulator commits and broadcasts the ball before
  enqueueing commentary work. The bounded background worker returns an
  immediate deterministic template if a cache entry is unavailable; optional
  LLM lookahead populates validated cache entries. Commentary work is not
  awaited by the live delivery path.
- **Ask:** obvious score, run-rate, and top-scorer questions use local
  classification. Otherwise the LLM may return only an allowed intent and an
  optional player name. Python queries stored ball rows, computes the values,
  writes the response, and returns evidence sequence numbers. Unknown or
  out-of-scope questions are refused; the LLM does not write SQL or answer
  statistics directly.
- **Moderation:** a local English/Hinglish blocklist runs before the optional
  LLM classifier. Provider work has a short timeout; if the provider is
  unavailable, the local blocklist still applies.
- **Innings summaries:** code selects the top scorer, best bowler, and biggest
  over. The optional LLM phrases those facts; output is checked against
  allowed names and numbers, with a template fallback.
- Provider keys, daily task caps, and request-per-minute budgets are configured
  server-side. The budgets are in process memory, not shared across instances.

## Trade-offs and known boundaries

- SQLite is the local default; production configuration uses async PostgreSQL.
  The SQLAlchemy PostgreSQL pool is configured for 5 connections plus 5
  overflow connections per process.
- `Base.metadata.create_all()` creates missing tables but is not a versioned
  migration system. Changes that alter existing columns require an explicit
  migration process before deploying to an existing database.
- The simulator uses a process-local asyncio lock and a PostgreSQL advisory
  transaction lock for its database write path. Predictions share the local
  lock and take the advisory lock in PostgreSQL. The advisory lock does not
  distribute WebSocket events between instances.
- Rate-limit state and the WebSocket hub are process-local. A restart clears
  them. The React service worker caches the app shell and a client-side score
  snapshot; it deliberately does not cache API responses or WebSocket traffic.
- Password-reset delivery depends on configured Brevo HTTPS API or SMTP
  settings. No mail provider credentials are committed to the repository, and
  outbound delivery depends on the operator's deployment environment.

## What breaks first at 100,000 fans

There is no 100,000-client test or demonstrated capacity estimate. The current
implementation cannot admit that load: `/ws` caps a process at **500 total
connections** and **100 per client IP**. The Docker deployment runs one Uvicorn
worker, and each process owns its own hub.

Before reaching that scale, the connection cap would reject additional
WebSockets. If that cap were merely raised, each broadcast would still walk
the full in-memory client set, and each client would retain a sender task and
a bounded queue (100 messages by default). Reconnect bursts also issue
database replay reads; the database pool is small. These are code-visible
bottlenecks, not measured thresholds.

Horizontal instances require `REDIS_URL` to share WebSocket broadcasts (the
optional `RedisPubSubBridge` is implemented and unit-tested, though real-Redis
two-instance testing remains to be executed against a live Redis server). Even
with Redis pub/sub enabled, rate-limit state remains process-local and would
need a distributed store, database capacity planning, and staged load testing
with stalled clients and reconnect storms. The recorded 50-client evidence
measures observed inter-client arrival spread and estimated delay with ±550 ms
clock-offset uncertainty.
