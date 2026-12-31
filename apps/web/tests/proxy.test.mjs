import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { test } from "node:test";
import {
  buildUpstreamUrl,
  copyRequestHeaders,
  copyResponseHeaders,
  forwardApiRequest,
} from "../src/lib/proxy.ts";

test("buildUpstreamUrl permits safe API paths and preserves query strings", () => {
  const url = buildUpstreamUrl(
    "http://127.0.0.1:8000",
    ["auth", "sessions"],
    "?page=2&page_size=20",
  );
  assert.ok(url);
  assert.equal(url.toString(), "http://127.0.0.1:8000/api/v1/auth/sessions?page=2&page_size=20");
});

test("buildUpstreamUrl rejects traversal and invalid segments", () => {
  assert.equal(buildUpstreamUrl("http://127.0.0.1:8000", [], ""), null);
  assert.equal(buildUpstreamUrl("http://127.0.0.1:8000", ["..", "health"], ""), null);
  assert.equal(buildUpstreamUrl("http://127.0.0.1:8000", ["%2e%2e", "secret"], ""), null);
  assert.equal(buildUpstreamUrl("http://127.0.0.1:8000", ["a/b"], ""), null);
  assert.equal(buildUpstreamUrl("http://127.0.0.1:8000", ["a\\b"], ""), null);
  assert.equal(buildUpstreamUrl("http://127.0.0.1:8000", ["%ZZ"], ""), null);
  assert.equal(buildUpstreamUrl("ftp://127.0.0.1:8000", ["auth", "me"], ""), null);
});

test("copyRequestHeaders forwards only allowlisted headers and injects request id", () => {
  const incoming = new Headers({
    cookie: "mmm_session=abc; mmm_csrf=xyz",
    origin: "http://localhost:3000",
    "x-csrf-token": "xyz",
    "content-type": "application/json",
    authorization: "Bearer should-not-pass",
    "x-internal-bypass": "nope",
  });
  const out = copyRequestHeaders(incoming);
  assert.equal(out.get("cookie"), "mmm_session=abc; mmm_csrf=xyz");
  assert.equal(out.get("origin"), "http://localhost:3000");
  assert.equal(out.get("x-csrf-token"), "xyz");
  assert.equal(out.get("authorization"), null);
  assert.equal(out.get("x-internal-bypass"), null);
  assert.ok(out.get("x-request-id"));
});

test("copyResponseHeaders preserves multiple Set-Cookie headers separately", () => {
  const upstream = new Headers({
    "content-type": "application/json",
    "referrer-policy": "no-referrer",
    "x-request-id": "req-123",
    "content-disposition": 'attachment; filename="summary.csv"',
  });
  upstream.append("set-cookie", "mmm_session=tok1; Path=/; HttpOnly; SameSite=Lax");
  upstream.append("set-cookie", "mmm_csrf=csrf1; Path=/; SameSite=Lax");

  const out = copyResponseHeaders(upstream, "http://127.0.0.1:8000");
  const cookies = out.getSetCookie();
  assert.equal(cookies.length, 2);
  assert.match(cookies[0], /^mmm_session=tok1;/);
  assert.match(cookies[1], /^mmm_csrf=csrf1;/);
  assert.equal(out.get("referrer-policy"), "no-referrer");
  assert.equal(out.get("x-request-id"), "req-123");
  assert.equal(out.get("content-disposition"), 'attachment; filename="summary.csv"');
});

test("copyResponseHeaders sanitizes redirect Location headers", () => {
  const safeRelative = new Headers({ location: "/api/v1/workspaces/1" });
  assert.equal(
    copyResponseHeaders(safeRelative, "http://127.0.0.1:8000").get("location"),
    "/api/v1/workspaces/1",
  );

  const sameOriginApi = new Headers({ location: "http://127.0.0.1:8000/api/v1/auth/me?x=1" });
  assert.equal(
    copyResponseHeaders(sameOriginApi, "http://127.0.0.1:8000").get("location"),
    "/api/v1/auth/me?x=1",
  );

  const external = new Headers({ location: "https://evil.example/steal" });
  assert.equal(copyResponseHeaders(external, "http://127.0.0.1:8000").get("location"), null);

  const protocolRelative = new Headers({ location: "//evil.example/steal" });
  assert.equal(
    copyResponseHeaders(protocolRelative, "http://127.0.0.1:8000").get("location"),
    null,
  );
});

test("forwardApiRequest preserves multi Set-Cookie and forwards POST body", async () => {
  let capturedUrl = "";
  let capturedMethod = "";
  let capturedBody = "";
  let capturedCookie = "";
  let capturedCsrf = "";

  const mockFetch = async (input, init) => {
    capturedUrl = input.toString();
    capturedMethod = init.method;
    capturedBody = new TextDecoder().decode(init.body);
    capturedCookie = init.headers.get("cookie");
    capturedCsrf = init.headers.get("x-csrf-token");

    const headers = new Headers({ "content-type": "application/json" });
    headers.append("set-cookie", "mmm_session=s1; Path=/; HttpOnly; SameSite=Lax");
    headers.append("set-cookie", "mmm_csrf=c1; Path=/; SameSite=Lax");
    return new Response(JSON.stringify({ success: true, data: { ok: true }, meta: {} }), {
      status: 200,
      headers,
    });
  };

  const req = new Request("http://localhost:3000/api/v1/auth/login", {
    method: "POST",
    headers: {
      "content-type": "application/json",
      cookie: "old=1",
      "x-csrf-token": "prev",
    },
    body: JSON.stringify({ hello: "world" }),
  });

  const res = await forwardApiRequest(req, ["auth", "login"], {
    baseUrl: "http://127.0.0.1:8000",
    fetchImpl: mockFetch,
  });

  assert.equal(capturedUrl, "http://127.0.0.1:8000/api/v1/auth/login");
  assert.equal(capturedMethod, "POST");
  assert.equal(capturedBody, '{"hello":"world"}');
  assert.equal(capturedCookie, "old=1");
  assert.equal(capturedCsrf, "prev");
  assert.equal(res.status, 200);
  assert.equal(res.headers.getSetCookie().length, 2);
});

test("forwardApiRequest rejects oversized declared Content-Length with 413", async () => {
  let called = false;
  const req = new Request("http://localhost:3000/api/v1/example", {
    method: "POST",
    headers: {
      "content-type": "application/json",
      "content-length": "9999999",
    },
    body: JSON.stringify({ small: true }),
  });

  const res = await forwardApiRequest(req, ["example"], {
    baseUrl: "http://127.0.0.1:8000",
    maxRequestBytes: 1024,
    fetchImpl: async () => {
      called = true;
      return new Response("unexpected", { status: 200 });
    },
  });

  assert.equal(called, false);
  assert.equal(res.status, 413);
  const body = await res.json();
  assert.equal(body.success, false);
  assert.equal(body.error.code, "PAYLOAD_TOO_LARGE");
});

test("forwardApiRequest enforces streaming request byte limit even when Content-Length is spoofed", async () => {
  let called = false;
  const oversized = new Uint8Array(64).fill(65);
  const stream = new ReadableStream({
    start(controller) {
      controller.enqueue(oversized.slice(0, 32));
      controller.enqueue(oversized.slice(32));
      controller.close();
    },
  });
  const req = new Request("http://localhost:3000/api/v1/example", {
    method: "POST",
    headers: {
      "content-type": "application/octet-stream",
      "content-length": "4",
    },
    body: stream,
    duplex: "half",
  });

  const res = await forwardApiRequest(req, ["example"], {
    baseUrl: "http://127.0.0.1:8000",
    maxRequestBytes: 50,
    fetchImpl: async () => {
      called = true;
      return new Response("unexpected", { status: 200 });
    },
  });

  assert.equal(called, false);
  assert.equal(res.status, 413);
  const body = await res.json();
  assert.equal(body.error.code, "PAYLOAD_TOO_LARGE");
});

test("forwardApiRequest rejects oversized upstream response (declared and streamed) with 502", async () => {
  const req1 = new Request("http://localhost:3000/api/v1/large-declared");
  const res1 = await forwardApiRequest(req1, ["large-declared"], {
    baseUrl: "http://127.0.0.1:8000",
    maxResponseBytes: 10,
    fetchImpl: async () =>
      new Response("0123456789ABCDEF", {
        status: 200,
        headers: { "content-length": "16" },
      }),
  });
  assert.equal(res1.status, 502);
  assert.equal((await res1.json()).error.code, "BAD_GATEWAY");

  const req2 = new Request("http://localhost:3000/api/v1/large-stream");
  const stream = new ReadableStream({
    start(controller) {
      controller.enqueue(new Uint8Array(8));
      controller.enqueue(new Uint8Array(8));
      controller.close();
    },
  });
  const res2 = await forwardApiRequest(req2, ["large-stream"], {
    baseUrl: "http://127.0.0.1:8000",
    maxResponseBytes: 10,
    fetchImpl: async () => new Response(stream, { status: 200 }),
  });
  assert.equal(res2.status, 502);
  assert.equal((await res2.json()).error.code, "BAD_GATEWAY");
});

test("forwardApiRequest handles HEAD, 204 No Content, and 302 redirect cleanly", async () => {
  const headReq = new Request("http://localhost:3000/api/v1/ping", { method: "HEAD" });
  const headRes = await forwardApiRequest(headReq, ["ping"], {
    baseUrl: "http://127.0.0.1:8000",
    fetchImpl: async () =>
      new Response("should-be-dropped", { status: 200, headers: { etag: '"v1"' } }),
  });
  assert.equal(headRes.status, 200);
  assert.equal(headRes.headers.get("etag"), '"v1"');
  assert.equal((await headRes.arrayBuffer()).byteLength, 0);

  const noContentReq = new Request("http://localhost:3000/api/v1/item", { method: "DELETE" });
  const noContentRes = await forwardApiRequest(noContentReq, ["item"], {
    baseUrl: "http://127.0.0.1:8000",
    fetchImpl: async () => new Response(null, { status: 204 }),
  });
  assert.equal(noContentRes.status, 204);
  assert.equal((await noContentRes.arrayBuffer()).byteLength, 0);

  const redirReq = new Request("http://localhost:3000/api/v1/old");
  const redirRes = await forwardApiRequest(redirReq, ["old"], {
    baseUrl: "http://127.0.0.1:8000",
    fetchImpl: async () =>
      new Response(null, {
        status: 302,
        headers: { location: "http://127.0.0.1:8000/api/v1/new" },
      }),
  });
  assert.equal(redirRes.status, 302);
  assert.equal(redirRes.headers.get("location"), "/api/v1/new");
});

test("forwardApiRequest returns 504 GATEWAY_TIMEOUT on timeout and 502 on client abort", async () => {
  const reqTimeout = new Request("http://localhost:3000/api/v1/slow");
  const resTimeout = await forwardApiRequest(reqTimeout, ["slow"], {
    baseUrl: "http://127.0.0.1:8000",
    timeoutMs: 25,
    fetchImpl: async (_url, init) =>
      await new Promise((_resolve, reject) => {
        init.signal.addEventListener("abort", () => reject(new Error("aborted")));
      }),
  });
  assert.equal(resTimeout.status, 504);
  assert.equal((await resTimeout.json()).error.code, "GATEWAY_TIMEOUT");

  const abortController = new AbortController();
  abortController.abort();
  const reqAborted = new Request("http://localhost:3000/api/v1/cancelled", {
    signal: abortController.signal,
  });
  const resAborted = await forwardApiRequest(reqAborted, ["cancelled"], {
    baseUrl: "http://127.0.0.1:8000",
    fetchImpl: async () => new Response("unexpected", { status: 200 }),
  });
  assert.equal(resAborted.status, 502);
  assert.equal((await resAborted.json()).error.code, "BAD_GATEWAY");
});

test("forwardApiRequest returns safe 502 envelope when upstream fails", async () => {
  const req = new Request("http://localhost:3000/api/v1/auth/me", { method: "GET" });
  const res = await forwardApiRequest(req, ["auth", "me"], {
    baseUrl: "http://127.0.0.1:8000",
    fetchImpl: async () => {
      throw new Error("ECONNREFUSED secret-internal-detail");
    },
  });

  assert.equal(res.status, 502);
  const body = await res.json();
  assert.equal(body.success, false);
  assert.equal(body.error.code, "BAD_GATEWAY");
  assert.equal(JSON.stringify(body).includes("secret-internal-detail"), false);
  assert.ok(body.meta.request_id);
});

test("forwardApiRequest blocks raw traversal and segment traversal without calling upstream", async () => {
  let called = false;
  const mockFetch = async () => {
    called = true;
    return new Response("unexpected", { status: 200 });
  };

  const req1 = new Request("http://localhost:3000/api/v1/..%2fhealth/live");
  const res1 = await forwardApiRequest(req1, ["health", "live"], {
    baseUrl: "http://127.0.0.1:8000",
    fetchImpl: mockFetch,
  });
  assert.equal(called, false);
  assert.equal(res1.status, 400);
  assert.equal((await res1.json()).error.code, "VALIDATION_ERROR");

  const req2 = new Request("http://localhost:3000/api/v1/ok");
  const res2 = await forwardApiRequest(req2, ["..", "secret"], {
    baseUrl: "http://127.0.0.1:8000",
    fetchImpl: mockFetch,
  });
  assert.equal(called, false);
  assert.equal(res2.status, 400);
  assert.equal((await res2.json()).error.code, "VALIDATION_ERROR");
});

test("server-only marker rejects importing server-config.ts and proxy.ts outside react-server", () => {
  for (const mod of ["./src/lib/server-config.ts", "./src/lib/proxy.ts"]) {
    assert.throws(
      () => {
        execFileSync(process.execPath, ["--input-type=module", "-e", `import "${mod}";`], {
          stdio: "pipe",
        });
      },
      (err) => {
        const stderr = err && err.stderr ? err.stderr.toString("utf8") : "";
        return stderr.includes("cannot be imported from a Client Component module");
      },
    );
  }
});
