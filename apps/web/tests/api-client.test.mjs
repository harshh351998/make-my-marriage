import assert from "node:assert/strict";
import { test } from "node:test";
import {
  ApiClientError,
  apiFetch,
  normalizeClientApiPath,
  readCsrfTokenFromCookieString,
} from "../src/lib/api-client.ts";

test("readCsrfTokenFromCookieString prefers __Host-mmm_csrf and safely handles malformed values", () => {
  assert.equal(
    readCsrfTokenFromCookieString("mmm_csrf=devtok; __Host-mmm_csrf=prodtok"),
    "prodtok",
  );
  assert.equal(readCsrfTokenFromCookieString("other=1; mmm_csrf=hello%2Bworld"), "hello+world");
  assert.equal(readCsrfTokenFromCookieString("mmm_csrf=%E0%A4%A"), null);
  assert.equal(readCsrfTokenFromCookieString("mmm_csrf="), null);
  assert.equal(readCsrfTokenFromCookieString(""), null);
});

test("normalizeClientApiPath accepts relative API paths and rejects external/traversal paths", () => {
  assert.equal(normalizeClientApiPath("/workspaces"), "/api/v1/workspaces");
  assert.equal(normalizeClientApiPath("workspaces/1"), "/api/v1/workspaces/1");
  assert.equal(normalizeClientApiPath("/api/v1/health"), "/api/v1/health");

  for (const bad of [
    "",
    "https://evil.example/api/v1/auth/me",
    "http://127.0.0.1:8000/api/v1/auth/me",
    "//evil.example/steal",
    "/../secret",
    "/api/v1/%2e%2e/secret",
    "/foo\\bar",
  ]) {
    assert.throws(
      () => normalizeClientApiPath(bad),
      (err) => err instanceof ApiClientError && err.status === 400 && err.code === "VALIDATION_ERROR",
    );
  }
});

test("apiFetch parses success and error envelopes safely", async () => {
  const okRes = await apiFetch("/sample", {
    fetchImpl: async (url, init) => {
      assert.equal(url, "/api/v1/sample");
      assert.equal(init.credentials, "same-origin");
      return new Response(
        JSON.stringify({ success: true, data: { value: 42 }, meta: { request_id: "r1" } }),
        { status: 200, headers: { "content-type": "application/json" } },
      );
    },
  });
  assert.equal(okRes.data.value, 42);
  assert.equal(okRes.meta.request_id, "r1");

  await assert.rejects(
    () =>
      apiFetch("/forbidden", {
        fetchImpl: async () =>
          new Response(
            JSON.stringify({
              success: false,
              error: { code: "PERMISSION_DENIED", message: "Denied." },
              meta: { request_id: "r2" },
            }),
            { status: 403, headers: { "content-type": "application/json" } },
          ),
      }),
    (err) =>
      err instanceof ApiClientError &&
      err.status === 403 &&
      err.code === "PERMISSION_DENIED" &&
      err.requestId === "r2",
  );
});

test("apiFetch converts malformed JSON, 204, and timeout into predictable results", async () => {
  await assert.rejects(
    () =>
      apiFetch("/bad-json", {
        fetchImpl: async () =>
          new Response("{not-json", {
            status: 500,
            headers: { "content-type": "application/json", "x-request-id": "r3" },
          }),
      }),
    (err) =>
      err instanceof ApiClientError &&
      err.code === "INVALID_RESPONSE" &&
      err.requestId === "r3",
  );

  const empty = await apiFetch("/no-content", {
    method: "DELETE",
    fetchImpl: async () => new Response(null, { status: 204 }),
  });
  assert.equal(empty.data, null);

  await assert.rejects(
    () =>
      apiFetch("/slow", {
        timeoutMs: 25,
        fetchImpl: async (_url, init) =>
          await new Promise((_resolve, reject) => {
            init.signal.addEventListener("abort", () => reject(new Error("aborted")));
          }),
      }),
    (err) => err instanceof ApiClientError && err.status === 504 && err.code === "GATEWAY_TIMEOUT",
  );
});
