import assert from "node:assert/strict";
import { test } from "node:test";
import { forwardApiRequest } from "../src/lib/proxy.ts";
import {
  buildContentSecurityPolicy,
  buildGlobalSecurityHeaders,
  isHttpsDeployment,
} from "../src/lib/security-headers.mjs";

function headerMap(headers) {
  return new Map(headers.map((h) => [h.key, h.value]));
}

// --- H-5: Next.js proxy auth no-store enforcement ---

test("H-5: proxy forces cache-control no-store and pragma no-cache on auth routes", async () => {
  const req = new Request("http://localhost:3000/api/v1/auth/me", { method: "GET" });
  const res = await forwardApiRequest(req, ["auth", "me"], {
    baseUrl: "http://127.0.0.1:8000",
    fetchImpl: async () =>
      new Response(JSON.stringify({ success: true, data: {}, meta: {} }), {
        status: 200,
        headers: {
          "content-type": "application/json",
          "cache-control": "public, max-age=3600",
        },
      }),
  });

  assert.equal(res.status, 200);
  assert.equal(res.headers.get("cache-control"), "no-store");
  assert.equal(res.headers.get("pragma"), "no-cache");
});

test("H-5: proxy sets no-store on auth routes even when upstream omits cache-control", async () => {
  const req = new Request("http://localhost:3000/api/v1/auth/sessions", { method: "GET" });
  const res = await forwardApiRequest(req, ["auth", "sessions"], {
    baseUrl: "http://127.0.0.1:8000",
    fetchImpl: async () =>
      new Response(JSON.stringify({ success: true, data: [], meta: {} }), {
        status: 200,
        headers: { "content-type": "application/json" },
      }),
  });

  assert.equal(res.headers.get("cache-control"), "no-store");
  assert.equal(res.headers.get("pragma"), "no-cache");
});

test("H-5: proxy preserves upstream caching on non-auth routes", async () => {
  const req = new Request("http://localhost:3000/api/v1/catalog/themes", { method: "GET" });
  const res = await forwardApiRequest(req, ["catalog", "themes"], {
    baseUrl: "http://127.0.0.1:8000",
    fetchImpl: async () =>
      new Response(JSON.stringify({ success: true, data: [], meta: {} }), {
        status: 200,
        headers: {
          "content-type": "application/json",
          "cache-control": "public, max-age=60",
        },
      }),
  });

  assert.equal(res.headers.get("cache-control"), "public, max-age=60");
  assert.equal(res.headers.get("pragma"), null);
});

// --- H-6: CSP & HTTPS-only HSTS ---

test("H-6: development CSP allows HMR eval and omits HSTS & upgrade-insecure-requests", () => {
  const env = { NODE_ENV: "development", MMM_WEB_ORIGIN: "http://localhost:3000" };
  assert.equal(isHttpsDeployment(env), false);
  const map = headerMap(buildGlobalSecurityHeaders(env));
  const csp = map.get("Content-Security-Policy");
  assert.match(csp, /default-src 'self'/);
  assert.match(csp, /script-src 'self' 'unsafe-inline' 'unsafe-eval'/);
  assert.match(csp, /object-src 'none'/);
  assert.match(csp, /base-uri 'self'/);
  assert.match(csp, /form-action 'self'/);
  assert.match(csp, /frame-ancestors 'none'/);
  assert.doesNotMatch(csp, /upgrade-insecure-requests/);
  assert.equal(map.has("Strict-Transport-Security"), false);
});

test("H-6: production over HTTP omits unsafe-eval, HSTS, and upgrade-insecure-requests", () => {
  const env = { NODE_ENV: "production", MMM_WEB_ORIGIN: "http://localhost:3000" };
  assert.equal(isHttpsDeployment(env), false);
  const map = headerMap(buildGlobalSecurityHeaders(env));
  const csp = map.get("Content-Security-Policy");
  assert.doesNotMatch(csp, /unsafe-eval/);
  assert.match(csp, /script-src 'self' 'unsafe-inline'/);
  assert.match(csp, /connect-src 'self'(?:;|$)/);
  assert.doesNotMatch(csp, /upgrade-insecure-requests/);
  assert.equal(map.has("Strict-Transport-Security"), false);
});

test("H-6: production HTTPS enables HSTS and upgrade-insecure-requests", () => {
  const envByOrigin = { NODE_ENV: "production", MMM_WEB_ORIGIN: "https://app.example.com" };
  assert.equal(isHttpsDeployment(envByOrigin), true);
  const map = headerMap(buildGlobalSecurityHeaders(envByOrigin));
  assert.match(map.get("Content-Security-Policy"), /upgrade-insecure-requests/);
  assert.equal(
    map.get("Strict-Transport-Security"),
    "max-age=31536000; includeSubDomains",
  );

  const envExplicitTrue = { NODE_ENV: "production", MMM_ENABLE_HSTS: "true" };
  assert.equal(isHttpsDeployment(envExplicitTrue), true);

  const envExplicitFalse = {
    NODE_ENV: "production",
    MMM_WEB_ORIGIN: "https://app.example.com",
    MMM_ENABLE_HSTS: "false",
  };
  assert.equal(isHttpsDeployment(envExplicitFalse), false);
  assert.doesNotMatch(buildContentSecurityPolicy(envExplicitFalse), /upgrade-insecure-requests/);
});
