/**
 * Lazy loader for Google Identity Services (no client secret, public client ID only).
 */

export const GOOGLE_GSI_SCRIPT_URL = "https://accounts.google.com/gsi/client";
// Fits comfortably inside a 360px viewport (360 - 32 backdrop pad - 32 card pad - 2 border = 294px).
export const GOOGLE_BUTTON_WIDTH = 280;
export const GOOGLE_BUTTON_HEIGHT = 44;

export interface GoogleCredentialResponse {
  credential?: string;
}

export interface GoogleAccountsId {
  initialize: (options: {
    client_id: string;
    callback: (response: GoogleCredentialResponse) => void;
    auto_select?: boolean;
    cancel_on_tap_outside?: boolean;
  }) => void;
  renderButton: (
    parent: HTMLElement,
    options: {
      theme?: "outline" | "filled_blue" | "filled_black";
      size?: "large" | "medium" | "small";
      text?: "signin_with" | "signup_with" | "continue_with";
      shape?: "rectangular" | "pill";
      width?: number;
    }
  ) => void;
}

interface WindowWithGoogle extends Window {
  google?: {
    accounts?: {
      id?: GoogleAccountsId;
    };
  };
}

let gsiLoadPromise: Promise<GoogleAccountsId> | null = null;
let initializedClientId: string | null = null;
let activeCredentialHandler: ((response: GoogleCredentialResponse) => void) | null = null;

export function isGoogleSignInEnabled(clientId: string | null | undefined): clientId is string {
  return typeof clientId === "string" && clientId.trim().length > 0;
}

/**
 * Call google.accounts.id.initialize() at most once per client ID while keeping the
 * credential callback pointed at the currently mounted sign-in dialog.
 */
export function initializeGoogleOnce(
  googleId: GoogleAccountsId,
  clientId: string,
  onCredential: (response: GoogleCredentialResponse) => void
): boolean {
  activeCredentialHandler = onCredential;
  if (initializedClientId === clientId) {
    return false;
  }
  initializedClientId = clientId;
  googleId.initialize({
    client_id: clientId,
    callback: (resp) => {
      activeCredentialHandler?.(resp);
    },
    auto_select: false,
    cancel_on_tap_outside: true,
  });
  return true;
}

export function clearGoogleCredentialHandler(
  handler: (response: GoogleCredentialResponse) => void
): void {
  if (activeCredentialHandler === handler) {
    activeCredentialHandler = null;
  }
}

/** Test helper to reset singleton initialization state between unit tests. */
export function resetGoogleInitForTests(): void {
  initializedClientId = null;
  activeCredentialHandler = null;
  gsiLoadPromise = null;
}

export function readCspNonce(
  doc: Pick<Document, "querySelector"> | null = typeof document !== "undefined" ? document : null
): string | null {
  const value = doc?.querySelector('meta[name="csp-nonce"]')?.getAttribute("content")?.trim();
  return value || null;
}

export function loadGoogleIdentityServices(): Promise<GoogleAccountsId> {
  if (typeof window === "undefined") {
    return Promise.reject(new Error("Google Sign-In is only available in the browser."));
  }
  const win = window as WindowWithGoogle;
  if (win.google?.accounts?.id) {
    return Promise.resolve(win.google.accounts.id);
  }
  if (gsiLoadPromise) {
    return gsiLoadPromise;
  }

  gsiLoadPromise = new Promise<GoogleAccountsId>((resolve, reject) => {
    const existing = document.querySelector<HTMLScriptElement>(
      `script[src="${GOOGLE_GSI_SCRIPT_URL}"]`
    );
    const script = existing ?? document.createElement("script");
    const nonce = readCspNonce();
    if (nonce && !script.nonce) {
      // Google Identity Services reads document.currentScript.nonce and applies it
      // to dynamically injected <style> elements, keeping strict CSP without 'unsafe-inline'.
      script.nonce = nonce;
    }

    const onLoad = () => {
      const api = (window as WindowWithGoogle).google?.accounts?.id;
      if (api) {
        resolve(api);
      } else {
        gsiLoadPromise = null;
        reject(new Error("Google Sign-In failed to initialize."));
      }
    };

    const onError = () => {
      gsiLoadPromise = null;
      reject(new Error("Could not load Google Sign-In script."));
    };

    script.addEventListener("load", onLoad, { once: true });
    script.addEventListener("error", onError, { once: true });

    if (!existing) {
      script.src = GOOGLE_GSI_SCRIPT_URL;
      script.async = true;
      script.defer = true;
      document.head.appendChild(script);
    }
  });

  return gsiLoadPromise;
}
