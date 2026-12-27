import { FormEvent, useEffect, useRef, useState } from "react";
import { ApiError, login, loginWithGoogle, signup } from "../lib/api";
import {
  clearGoogleCredentialHandler,
  GOOGLE_BUTTON_WIDTH,
  initializeGoogleOnce,
  isGoogleSignInEnabled,
  loadGoogleIdentityServices,
  type GoogleCredentialResponse,
} from "../lib/googleAuth";
import type { AuthResponse } from "../lib/types";

interface AuthModalProps {
  open: boolean;
  googleClientId?: string | null;
  onClose: () => void;
  onAuthenticated: (auth: AuthResponse) => void;
}

interface GoogleSignInButtonProps {
  clientId: string;
  onCredential: (response: GoogleCredentialResponse) => void;
}

/**
 * Renders the Google button once on mount with a fixed width so live ball updates,
 * typing, and tab switches never re-initialize or resize the iframe.
 */
function GoogleSignInButton({ clientId, onCredential }: GoogleSignInButtonProps) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const renderedRef = useRef(false);
  const onCredentialRef = useRef(onCredential);
  const [googleError, setGoogleError] = useState<string | null>(null);

  useEffect(() => {
    onCredentialRef.current = onCredential;
  }, [onCredential]);

  useEffect(() => {
    let active = true;
    const handleCredential = (resp: GoogleCredentialResponse) => {
      onCredentialRef.current(resp);
    };

    loadGoogleIdentityServices()
      .then((googleId) => {
        if (!active || !containerRef.current) return;
        initializeGoogleOnce(googleId, clientId, handleCredential);
        if (renderedRef.current || containerRef.current.childElementCount > 0) return;
        renderedRef.current = true;
        googleId.renderButton(containerRef.current, {
          theme: "outline",
          size: "large",
          text: "continue_with",
          shape: "rectangular",
          width: GOOGLE_BUTTON_WIDTH,
        });
      })
      .catch(() => {
        if (active) {
          setGoogleError("Google Sign-In could not load right now. Use email and password instead.");
        }
      });

    return () => {
      active = false;
      clearGoogleCredentialHandler(handleCredential);
    };
  }, [clientId]);

  return (
    <div className="google-auth-section">
      <div className="auth-divider" aria-hidden="true">
        <span>or</span>
      </div>
      <div
        ref={containerRef}
        className="google-btn-wrap"
        aria-label="Sign in with Google"
      />
      {googleError && (
        <p className="muted-small google-auth-note" role="status">
          {googleError}
        </p>
      )}
    </div>
  );
}

export default function AuthModal({
  open,
  googleClientId = null,
  onClose,
  onAuthenticated,
}: AuthModalProps) {
  const [mode, setMode] = useState<"login" | "signup">("login");
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const onAuthenticatedRef = useRef(onAuthenticated);
  const onCloseRef = useRef(onClose);
  const googleEnabled = isGoogleSignInEnabled(googleClientId);

  useEffect(() => {
    onAuthenticatedRef.current = onAuthenticated;
    onCloseRef.current = onClose;
  }, [onAuthenticated, onClose]);

  useEffect(() => {
    if (!open) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") onCloseRef.current();
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [open]);

  if (!open) return null;

  async function handleGoogleCredential(response: GoogleCredentialResponse) {
    if (!response.credential) {
      setError("Google sign-in did not return a valid token.");
      return;
    }
    setSubmitting(true);
    setError(null);
    try {
      const auth = await loginWithGoogle(response.credential);
      onAuthenticatedRef.current(auth);
      onCloseRef.current();
    } catch (err) {
      if (err instanceof ApiError) {
        setError(err.message);
      } else {
        setError("Network error during Google sign-in. Please try again.");
      }
    } finally {
      setSubmitting(false);
    }
  }

  async function handleSubmit(event: FormEvent) {
    event.preventDefault();
    setSubmitting(true);
    setError(null);
    try {
      const auth =
        mode === "login"
          ? await login(email, password)
          : await signup(email, password, name);
      setPassword("");
      onAuthenticated(auth);
      onClose();
    } catch (err) {
      if (err instanceof ApiError) {
        setError(err.message);
      } else {
        setError("Network error. Please try again.");
      }
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div className="modal-backdrop" role="dialog" aria-modal="true" aria-labelledby="auth-title">
      <div className="modal-card">
        <div className="modal-head">
          <h2 id="auth-title">{mode === "login" ? "Sign in" : "Create account"}</h2>
          <button
            type="button"
            className="btn btn-secondary btn-icon"
            onClick={onClose}
            aria-label="Close sign in dialog"
          >
            ✕
          </button>
        </div>

        <div className="auth-switch" role="tablist" aria-label="Authentication mode">
          <button
            type="button"
            role="tab"
            aria-selected={mode === "login"}
            className={`switch-btn ${mode === "login" ? "switch-btn-active" : ""}`}
            onClick={() => {
              setMode("login");
              setError(null);
            }}
          >
            Sign in
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={mode === "signup"}
            className={`switch-btn ${mode === "signup" ? "switch-btn-active" : ""}`}
            onClick={() => {
              setMode("signup");
              setError(null);
            }}
          >
            Sign up
          </button>
        </div>

        <form onSubmit={handleSubmit} className="auth-form">
          {mode === "signup" && (
            <label className="field">
              <span>Name</span>
              <input
                type="text"
                autoComplete="name"
                required
                minLength={1}
                maxLength={120}
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder="Your display name"
              />
            </label>
          )}

          <label className="field">
            <span>Email</span>
            <input
              type="email"
              autoComplete="email"
              required
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              placeholder="fan@example.com"
            />
          </label>

          <label className="field">
            <span>Password</span>
            <input
              type="password"
              autoComplete={mode === "login" ? "current-password" : "new-password"}
              required
              minLength={mode === "signup" ? 6 : 1}
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              placeholder={mode === "signup" ? "At least 6 characters" : "Your password"}
            />
          </label>

          {error && (
            <p className="feedback feedback-error" role="alert">
              {error}
            </p>
          )}

          <button type="submit" className="btn btn-primary btn-full" disabled={submitting}>
            {submitting
              ? "Please wait..."
              : mode === "login"
              ? "Sign in"
              : "Create fan account"}
          </button>
        </form>

        {googleEnabled && googleClientId && (
          <GoogleSignInButton
            clientId={googleClientId}
            onCredential={handleGoogleCredential}
          />
        )}
      </div>
    </div>
  );
}
