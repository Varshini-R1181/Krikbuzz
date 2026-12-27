import LegalFooter from "./LegalFooter";
import BrandMark from "./BrandMark";
import type { AppRoute } from "../lib/routes";

export const CONTACT_EMAIL = "varshinir38533@gmail.com";

interface LegalPageProps {
  page: "privacy" | "terms";
  onNavigate: (route: AppRoute) => void;
}

export default function LegalPage({ page, onNavigate }: LegalPageProps) {
  return (
    <div className="app-shell">
      <header className="top-bar">
        <a
          href="/"
          className="brand brand-link"
          onClick={(e) => {
            if (e.metaKey || e.ctrlKey || e.shiftKey || e.altKey || e.button !== 0) return;
            e.preventDefault();
            onNavigate("match");
          }}
        >
          <BrandMark />
          <span className="brand-copy">
            <span className="brand-name">Krikbuzz</span>
            <span className="brand-kicker">LIVE MATCH CENTRE</span>
          </span>
        </a>

        <a
          href="/"
          className="btn btn-secondary btn-sm btn-link"
          onClick={(e) => {
            if (e.metaKey || e.ctrlKey || e.shiftKey || e.altKey || e.button !== 0) return;
            e.preventDefault();
            onNavigate("match");
          }}
        >
          Back to match
        </a>
      </header>

      <main className="main-content">
        <article className="panel legal-card">
          {page === "privacy" ? <PrivacyContent /> : <TermsContent />}
        </article>
      </main>

      <LegalFooter activeRoute={page} onNavigate={onNavigate} />
    </div>
  );
}

function PrivacyContent() {
  return (
    <>
      <div className="legal-head">
        <h1>Privacy Policy</h1>
        <p className="legal-meta">Last updated: 27 December 2026</p>
        <p>
          This page explains in plain language what Krikbuzz Live stores, which services receive
          data, and how to ask for your data to be deleted. It describes only what the app code
          actually does today. You can read it without signing in.
        </p>
      </div>

      <section className="legal-section">
        <h2>1. Data we store in the database</h2>
        <p>
          You can watch the demo scoreboard, read the ball feed, see the leaderboard, and read chat
          without creating an account. If you sign up or interact with the app, we store:
        </p>
        <ul>
          <li>
            <strong>Account details:</strong> your display name (up to 120 characters), email
            address (lowercased and stored uniquely), a salted <code>bcrypt</code> hash of your
            password (we never store your plain-text password) or, if you sign in with Google, an
            internal Google account identifier sentinel (<code>google:&lt;sub&gt;</code>) so
            password sign-in is disabled for that account, and your account role (
            <code>fan</code> or <code>admin</code>).
          </li>
          <li>
            <strong>Predictions:</strong> your user ID, match ID, cycle, innings, over, chosen run
            bucket (<code>0-5</code>, <code>6-10</code>, or <code>11+</code>), and points awarded.
          </li>
          <li>
            <strong>Chat messages:</strong> your user ID, match ID, message text (up to 500
            characters), and timestamp.
          </li>
          <li>
            <strong>Password reset:</strong> the account ID, SHA-256 hash of a one-time reset token,
            expiry, and used timestamp. The raw token is sent to the submitted account email via the
            configured mail transport (Brevo HTTPS API or SMTP) and is not stored in the database.
          </li>
        </ul>
        <p>
          The app also stores simulated match data (balls, commentary, commentary cache, and innings
          summaries). Those tables contain demo cricket data only and no personal user details.
        </p>
      </section>

      <section className="legal-section">
        <h2>2. Temporary server memory (rate limits)</h2>
        <p>
          To stop spam and brute-force abuse, the server keeps short-lived counters in memory only
          (not in the database):
        </p>
        <ul>
          <li>
            Failed logins, signups, Ask questions (when signed out), and WebSocket connections use
            your client IP address (read from <code>X-Forwarded-For</code> behind Render&apos;s
            proxy) and, for failed logins, the submitted email address.
          </li>
          <li>
            Password reset requests use your client IP address and normalized email address;
            reset-token attempts use your client IP address.
          </li>
          <li>
            Chat messages and signed-in Ask questions use your user ID.
          </li>
        </ul>
        <p>
          These counters cover sliding windows of 10 seconds to 15 minutes and disappear
          automatically when they expire or when the server restarts.
        </p>
      </section>

      <section className="legal-section">
        <h2>3. AI providers, email delivery, and voice input</h2>
        <p>When configured on the server, the app may use these external services:</p>
        <ul>
          <li>
            <strong>Password reset email:</strong> when <code>BREVO_API_KEY</code> is set, the
            server sends the account email address, sender address (<code>BREVO_FROM</code>, or{" "}
            <code>SMTP_FROM</code> if unset), sender name (<code>BREVO_FROM_NAME</code>), and the
            one-time reset token to <strong>Brevo</strong> over HTTPS (
            <code>api.brevo.com/v3/smtp/email</code>). Otherwise, if SMTP is configured, the
            configured SMTP provider receives the account email address and one-time reset token
            over TLS (implicit TLS on port <code>465</code> or <code>STARTTLS</code> on other
            ports). No mail provider is configured by this repository by default.
          </li>
          <li>
            <strong>Chat moderation:</strong> Chat text first runs through a local English and
            Hinglish blocklist and HTML check. If allowed, only the message text (without your name,
            email, or user ID) may be sent to <strong>Groq</strong> (default model{" "}
            <code>openai/gpt-oss-20b</code>), falling back to <strong>Google Gemini</strong>{" "}
            (default model <code>gemini-3.5-flash-lite</code>) on error, rate limit, or timeout.
          </li>
          <li>
            <strong>Ask the match:</strong> Common questions about the score, run rate, or top
            scorer are answered directly from stored match balls with no AI call. Other questions
            send only the question text and demo match player names (without your name, email, or
            user ID) to <strong>Groq</strong>, falling back to <strong>Google Gemini</strong> if
            needed, strictly to classify the question intent. All numbers and answers come from our
            own code and stored balls.
          </li>
          <li>
            <strong>Commentary and innings summaries:</strong> Generated using{" "}
            <strong>Google Gemini</strong> from demo match ball data only. No user data is sent.
          </li>
          <li>
            <strong>Voice input (optional):</strong> If you tap the microphone button in Ask the
            match, the app uses your browser&apos;s built-in Web Speech API (<code>en-IN</code>).
            Your browser or operating system vendor processes the audio under its own privacy terms.
            Krikbuzz Live only puts the text transcript into the question box so you can review or
            edit it before sending.
          </li>
        </ul>
      </section>

      <section className="legal-section">
        <h2>4. Browser storage</h2>
        <p>We do not use tracking cookies, analytics scripts, or ads. The app stores only:</p>
        <ul>
          <li>
            <strong><code>localStorage</code> key <code>krikbuzz_token</code>:</strong> your signed
            login token (HS256 JWT, valid for 24 hours by default). It is removed when you sign out
            or if the server rejects it.
          </li>
          <li>
            <strong>
              <code>localStorage</code> key <code>krikbuzz_offline_snapshot_v1</code>:
            </strong>{" "}
            the last received demo scorecard, up to 180 recent balls, and a timestamp so the
            scoreboard remains readable offline.
          </li>
          <li>
            <strong>Service Worker cache (<code>krikbuzz-shell-v6</code>):</strong> same-origin{" "}
            <code>GET</code> app-shell files (<code>index.html</code>, web manifest, icons, and
            built JS/CSS files) so the app loads offline. It never caches <code>/api/*</code>{" "}
            (auth, chat, predictions, ask, matches), <code>/ws</code>, <code>/sw.js</code>, or any{" "}
            <code>POST</code> request.
          </li>
        </ul>
      </section>

      <section className="legal-section">
        <h2>5. Hosting</h2>
        <ul>
          <li>
            <strong>Render</strong> hosts the FastAPI server and built web app over HTTPS.
          </li>
          <li>
            <strong>Supabase</strong> hosts the PostgreSQL database in production (local
            development uses SQLite).
          </li>
          <li>
            <strong>Google Sign-In (optional):</strong> When enabled by the server, signing in with
            Google loads Google Identity Services from <code>accounts.google.com</code>. The server
            verifies the Google ID token and uses only your verified email, display name, and
            Google account ID (<code>sub</code>). Existing password accounts are never
            auto-linked.
          </li>
        </ul>
      </section>

      <section className="legal-section">
        <h2>6. Retention and deletion requests</h2>
        <p>
          Demo match ball history keeps the latest 12 replay cycles and prunes older cycles
          automatically. Your account, predictions, and chat messages remain in the database until
          deleted. There is no self-service delete-account button in the app yet.
        </p>
        <p>
          To request deletion of your account and data (or ask a privacy question), email{" "}
          <a href={`mailto:${CONTACT_EMAIL}`} className="legal-link">
            {CONTACT_EMAIL}
          </a>{" "}
          from the email address linked to your account. Deleting your account row also deletes your
          linked predictions and chat messages.
        </p>
      </section>
    </>
  );
}

function TermsContent() {
  return (
    <>
      <div className="legal-head">
        <h1>Terms of Use</h1>
        <p className="legal-meta">Last updated: 27 December 2026</p>
        <p>
          These plain-language terms apply when you use Krikbuzz Live. You can read them without
          signing in.
        </p>
      </div>

      <section className="legal-section">
        <h2>1. Demo match only</h2>
        <p>
          Krikbuzz Live is a demo web app that replays a simulated, looping T20 cricket match. It
          does not provide official or real-time cricket scores, and it does not involve real-money
          betting, prizes, or gambling.
        </p>
      </section>

      <section className="legal-section">
        <h2>2. Accounts</h2>
        <ul>
          <li>Every account created through signup receives the standard fan role.</li>
          <li>Keep your password private and use accurate email information.</li>
          <li>Password reset requires access to the account email and configured mail delivery.</li>
          <li>
            You are responsible for activity sent from your account while signed in. Sign out when
            using a shared device.
          </li>
        </ul>
      </section>

      <section className="legal-section">
        <h2>3. Predictions and leaderboard</h2>
        <p>
          Over-by-over predictions and leaderboard points are for entertainment only and have no
          cash value. Only one prediction per user is accepted for each open over before its first
          delivery is bowled.
        </p>
      </section>

      <section className="legal-section">
        <h2>4. Fan chat rules</h2>
        <ul>
          <li>
            Do not post abuse, slurs, harassment, threats, vulgarity, spam, or HTML/script content.
          </li>
          <li>
            Messages pass through automated moderation (local blocklist and, when configured, AI
            moderation) and may be rejected if flagged.
          </li>
          <li>Chat is limited to 500 characters per message and 5 messages per 10 seconds.</li>
        </ul>
      </section>

      <section className="legal-section">
        <h2>5. Ask the match and AI features</h2>
        <p>
          Ask answers are calculated from stored demo match balls, while commentary and innings
          summaries may be phrased by AI or generated from built-in templates. Features are provided
          &ldquo;as is&rdquo; without any warranty of accuracy or completeness.
        </p>
      </section>

      <section className="legal-section">
        <h2>6. Fair use and availability</h2>
        <p>
          Rate limits apply to logins, signups, chat, Ask requests, and WebSocket connections to
          keep the demo responsive for everyone. Because this app runs as a demo project on shared
          cloud infrastructure, uninterrupted uptime and permanent data storage are not guaranteed.
        </p>
      </section>

      <section className="legal-section">
        <h2>7. Changes and contact</h2>
        <p>
          We may update these terms as features change. Questions, feedback, or account deletion
          requests can be sent to{" "}
          <a href={`mailto:${CONTACT_EMAIL}`} className="legal-link">
            {CONTACT_EMAIL}
          </a>
          .
        </p>
      </section>
    </>
  );
}
