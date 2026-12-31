import assert from "node:assert/strict";
import test from "node:test";
import { resolveSafeNextPath } from "../src/components/auth/safe-next.ts";

test("resolveSafeNextPath accepts safe relative in-app paths", () => {
  assert.equal(resolveSafeNextPath("/settings/sessions"), "/settings/sessions");
  assert.equal(resolveSafeNextPath("/weddings?tab=events#top"), "/weddings?tab=events#top");
  assert.equal(resolveSafeNextPath("/"), "/");
});

test("resolveSafeNextPath rejects open redirects, encoded slashes, control chars, and auth loops", () => {
  const cases = [
    null,
    undefined,
    "",
    "https://evil.example/phish",
    "//evil.example/phish",
    "/\\evil.example",
    "/%5cevil.example",
    "/ok\r\nSet-Cookie: evil=1",
    "/auth/login",
    "/auth/login?next=/settings/sessions",
    "/auth/logout",
    "/auth/register",
    "/auth/reset-password",
    "/auth/verify-email",
  ];
  for (const input of cases) {
    assert.equal(
      resolveSafeNextPath(input),
      "/settings/sessions",
      `Expected fallback for ${String(input)}`,
    );
  }
});
