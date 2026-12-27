/**
 * Lazy loader for Google Identity Services (no client secret, public client ID only).
 */

export const GOOGLE_GSI_SCRIPT_URL = "https://accounts.google.com/gsi/client";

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

export function isGoogleSignInEnabled(clientId: string | null | undefined): clientId is string {
  return typeof clientId === "string" && clientId.trim().length > 0;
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
