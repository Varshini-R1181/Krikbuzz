import assert from "node:assert/strict";
import test from "node:test";
import { GOOGLE_GSI_SCRIPT_URL, isGoogleSignInEnabled } from "../src/lib/googleAuth.ts";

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
