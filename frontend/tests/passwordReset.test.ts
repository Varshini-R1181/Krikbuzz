import assert from "node:assert/strict";
import test from "node:test";
import {
  ApiError,
  confirmPasswordReset,
  requestPasswordReset,
} from "../src/lib/api.ts";

test("password reset API calls post email and one-time token payloads", async () => {
  const originalFetch = globalThis.fetch;
  const calls: Array<{ path: string; body: unknown }> = [];
  globalThis.fetch = async (input, init) => {
    calls.push({
      path: String(input),
      body: JSON.parse(String(init?.body)),
    });
    return new Response(JSON.stringify({ message: "Request received." }), {
      status: 202,
      headers: { "Content-Type": "application/json" },
    });
  };

  try {
    await requestPasswordReset("fan@example.com");
    await confirmPasswordReset("opaque-reset-token", "new-password");
  } finally {
    globalThis.fetch = originalFetch;
  }

  assert.deepEqual(calls, [
    {
      path: "/api/auth/password-reset/request",
      body: { email: "fan@example.com" },
    },
    {
      path: "/api/auth/password-reset/confirm",
      body: { token: "opaque-reset-token", new_password: "new-password" },
    },
  ]);
});

test("password reset request exposes unavailable-mail response instead of false success", async () => {
  const originalFetch = globalThis.fetch;
  globalThis.fetch = async () =>
    new Response(JSON.stringify({ detail: "Password reset email is temporarily unavailable." }), {
      status: 503,
      headers: { "Content-Type": "application/json" },
    });

  try {
    await assert.rejects(
      requestPasswordReset("fan@example.com"),
      (error: unknown) =>
        error instanceof ApiError &&
        error.status === 503 &&
        error.message === "Password reset email is temporarily unavailable."
    );
  } finally {
    globalThis.fetch = originalFetch;
  }
});
