import assert from "node:assert/strict";
import test from "node:test";
import {
  clearGoogleCredentialHandler,
  GOOGLE_BUTTON_HEIGHT,
  GOOGLE_BUTTON_WIDTH,
  GOOGLE_GSI_SCRIPT_URL,
  initializeGoogleOnce,
  isGoogleSignInEnabled,
  readCspNonce,
  resetGoogleInitForTests,
  type GoogleAccountsId,
  type GoogleCredentialResponse,
} from "../src/lib/googleAuth.ts";

test("isGoogleSignInEnabled hides button when client ID is missing or blank", () => {
  assert.equal(isGoogleSignInEnabled(null), false);
  assert.equal(isGoogleSignInEnabled(undefined), false);
  assert.equal(isGoogleSignInEnabled(""), false);
  assert.equal(isGoogleSignInEnabled("   "), false);
  assert.equal(isGoogleSignInEnabled("123.apps.googleusercontent.com"), true);
});

test("GOOGLE_GSI_SCRIPT_URL points to official Google Identity Services script", () => {
  assert.equal(GOOGLE_GSI_SCRIPT_URL, "https://accounts.google.com/gsi/client");
});

test("fixed Google button dimensions fit a 360px viewport and reserve height", () => {
  // 360px viewport - 32px backdrop padding - 32px card padding - 2px card border = 294px inner width.
  assert.ok(GOOGLE_BUTTON_WIDTH > 200 && GOOGLE_BUTTON_WIDTH <= 294);
  assert.equal(GOOGLE_BUTTON_HEIGHT, 44);
});

test("initializeGoogleOnce runs initialize() only once and routes to the latest handler", () => {
  resetGoogleInitForTests();
  let initCalls = 0;
  let capturedCallback: ((resp: GoogleCredentialResponse) => void) | null = null;
  const fakeApi: GoogleAccountsId = {
    initialize: (opts) => {
      initCalls += 1;
      capturedCallback = opts.callback;
    },
    renderButton: () => {},
  };

  const seen: string[] = [];
  const firstHandler = (resp: GoogleCredentialResponse) => seen.push(`first:${resp.credential}`);
  const secondHandler = (resp: GoogleCredentialResponse) => seen.push(`second:${resp.credential}`);

  assert.equal(initializeGoogleOnce(fakeApi, "client-1", firstHandler), true);
  assert.equal(initializeGoogleOnce(fakeApi, "client-1", secondHandler), false);
  assert.equal(initCalls, 1);

  capturedCallback?.({ credential: "tok-1" });
  assert.deepEqual(seen, ["second:tok-1"]);

  // Clearing an older handler must not remove the active handler.
  clearGoogleCredentialHandler(firstHandler);
  capturedCallback?.({ credential: "tok-2" });
  assert.deepEqual(seen, ["second:tok-1", "second:tok-2"]);

  clearGoogleCredentialHandler(secondHandler);
  capturedCallback?.({ credential: "tok-3" });
  assert.deepEqual(seen, ["second:tok-1", "second:tok-2"]);
});

test("readCspNonce extracts nonce from meta tag and returns null when empty", () => {
  const withNonce = {
    querySelector: (selector: string) =>
      selector === 'meta[name="csp-nonce"]'
        ? ({ getAttribute: () => " abc123nonce " } as Element)
        : null,
  };
  const emptyNonce = {
    querySelector: () => ({ getAttribute: () => "   " } as Element),
  };
  assert.equal(readCspNonce(withNonce), "abc123nonce");
  assert.equal(readCspNonce(emptyNonce), null);
  assert.equal(readCspNonce(null), null);
});
