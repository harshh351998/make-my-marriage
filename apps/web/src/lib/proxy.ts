import "server-only";

/**
 * Same-origin `/api/v1/*` proxy core logic (framework-light for direct unit testing).
 * Never logs cookies, CSRF tokens, request bodies, or authorization headers.
 *
 * Upload extensibility: JSON API routes default to a strict 1 MiB request cap.
 * Future controlled upload endpoints (e.g. F6 media) can pass an explicit
 * `maxRequestBytes` override without weakening default JSON API protection.
 */

export const DEFAULT_MAX_REQUEST_BYTES = 1 * 1024 * 1024; // 1 MiB (JSON API default)
export const DEFAULT_MAX_RESPONSE_BYTES = 10 * 1024 * 1024; // 10 MiB (proxy safety cap)
export const DEFAULT_TIMEOUT_MS = 15_000;

const FORWARDED_REQUEST_HEADERS = [
  "accept",
  "accept-language",
  "content-type",
  "cookie",
  "idempotency-key",
  "if-match",
  "origin",
  "referer",
  "x-csrf-token",
  "x-request-id",
] as const;

const FORWARDED_RESPONSE_HEADERS = [
  "cache-control",
  "content-disposition",
  "content-type",
  "etag",
  "referrer-policy",
  "retry-after",
  "vary",
  "x-request-id",
] as const;

const BODYLESS_METHODS = new Set(["GET", "HEAD"]);
const NULL_BODY_STATUSES = new Set([101, 204, 205, 304]);

export interface ReadBodyResult {
  ok: boolean;
  bytes?: Uint8Array<ArrayBuffer>;
  tooLarge?: boolean;
}

function hasUnsafeRawPath(rawUrl: string): boolean {
  const withoutOrigin = rawUrl.replace(/^https?:\/\/[^/?#]+/i, "");
  const pathnameOnly = withoutOrigin.split(/[?#]/, 1)[0] ?? "";
  if (
    pathnameOnly.includes("\\") ||
    pathnameOnly.includes("\0") ||
    /(^|\/|%2f|%5c)\.\.(\/|%2f|%5c|$)/i.test(pathnameOnly) ||
    /%2e%2e/i.test(pathnameOnly) ||
    /%5c/i.test(pathnameOnly) ||
    /%00/i.test(pathnameOnly)
  ) {
    return true;
  }
  return false;
}

export function buildUpstreamUrl(
  baseUrl: string,
  segments: readonly string[],
  search: string,
): URL | null {
  if (!Array.isArray(segments) || segments.length === 0) {
    return null;
  }

  const safeSegments: string[] = [];
  for (const raw of segments) {
    if (!raw || raw.length > 256) {
      return null;
    }
    let decoded: string;
    try {
      decoded = decodeURIComponent(raw);
    } catch {
      return null;
    }
    if (
      decoded === "." ||
      decoded === ".." ||
      decoded.includes("/") ||
      decoded.includes("\\") ||
      decoded.includes("\0")
    ) {
      return null;
    }
    safeSegments.push(encodeURIComponent(decoded));
  }

  let base: URL;
  try {
    base = new URL(baseUrl);
  } catch {
    return null;
  }
  if (base.protocol !== "http:" && base.protocol !== "https:") {
    return null;
  }

  const cleanBase = base.toString().replace(/\/+$/, "");
  const target = new URL(`${cleanBase}/api/v1/${safeSegments.join("/")}`);
  if (search) {
    target.search = search;
  }

  // Ensure path stays anchored strictly inside the upstream /api/v1/ prefix.
  if (target.origin !== base.origin || !target.pathname.startsWith("/api/v1/")) {
    return null;
  }
  return target;
}

export function copyRequestHeaders(incoming: Headers): Headers {
  const out = new Headers();
  for (const name of FORWARDED_REQUEST_HEADERS) {
    const value = incoming.get(name);
    if (value !== null) {
      out.set(name, value);
    }
  }
  if (!out.has("x-request-id")) {
    out.set("x-request-id", crypto.randomUUID());
  }
  return out;
}

function sanitizeRedirectLocation(location: string, upstreamOrigin: string): string | null {
  const trimmed = location.trim();
  if (!trimmed) {
    return null;
  }
  // Allow safe root-relative paths (reject protocol-relative "//evil.com").
  if (trimmed.startsWith("/") && !trimmed.startsWith("//")) {
    return trimmed;
  }
  try {
    const parsed = new URL(trimmed);
    if (parsed.origin === upstreamOrigin && parsed.pathname.startsWith("/api/v1/")) {
      return `${parsed.pathname}${parsed.search}${parsed.hash}`;
    }
  } catch {
    return null;
  }
  return null;
}

export function copyResponseHeaders(upstream: Headers, upstreamOrigin?: string): Headers {
  const out = new Headers();
  for (const name of FORWARDED_RESPONSE_HEADERS) {
    const value = upstream.get(name);
    if (value !== null) {
      out.set(name, value);
    }
  }

  const location = upstream.get("location");
  if (location !== null && upstreamOrigin) {
    const safeLocation = sanitizeRedirectLocation(location, upstreamOrigin);
    if (safeLocation !== null) {
      out.set("location", safeLocation);
    }
  }

  // Preserve EVERY Set-Cookie header separately (never collapse with .get()).
  const setCookies =
    typeof upstream.getSetCookie === "function" ? upstream.getSetCookie() : [];
  for (const cookie of setCookies) {
    out.append("set-cookie", cookie);
  }
  return out;
}

export function parseContentLengthHeader(headers: Headers): number | null {
  const raw = headers.get("content-length");
  if (raw === null) {
    return null;
  }
  const trimmed = raw.trim();
  if (!/^\d+$/.test(trimmed)) {
    return null;
  }
  const parsed = Number(trimmed);
  if (!Number.isSafeInteger(parsed) || parsed < 0) {
    return null;
  }
  return parsed;
}

export async function readStreamWithLimit(
  stream: ReadableStream<Uint8Array> | null,
  maxBytes: number,
): Promise<ReadBodyResult> {
  if (stream === null) {
    return { ok: true, bytes: undefined };
  }

  const reader = stream.getReader();
  const chunks: Uint8Array[] = [];
  let total = 0;

  try {
    while (true) {
      const { done, value } = await reader.read();
      if (done) {
        break;
      }
      if (!value || value.byteLength === 0) {
        continue;
      }
      total += value.byteLength;
      if (total > maxBytes) {
        await reader.cancel("payload_exceeds_limit").catch(() => undefined);
        return { ok: false, tooLarge: true };
      }
      chunks.push(value);
    }
  } catch {
    return { ok: false, tooLarge: false };
  } finally {
    reader.releaseLock();
  }

  if (total === 0) {
    return { ok: true, bytes: undefined };
  }

  const merged = new Uint8Array(new ArrayBuffer(total));
  let offset = 0;
  for (const chunk of chunks) {
    merged.set(chunk, offset);
    offset += chunk.byteLength;
  }
  return { ok: true, bytes: merged };
}

export function jsonErrorResponse(
  status: number,
  code: string,
  message: string,
  requestId: string,
): Response {
  return new Response(
    JSON.stringify({
      success: false,
      error: { code, message, details: [] },
      meta: { request_id: requestId },
    }),
    {
      status,
      headers: {
        "content-type": "application/json",
        "cache-control": "no-store",
        "x-request-id": requestId,
      },
    },
  );
}

export interface ProxyDependencies {
  baseUrl?: string;
  fetchImpl?: typeof fetch;
  timeoutMs?: number;
  maxRequestBytes?: number;
  maxResponseBytes?: number;
}

export async function forwardApiRequest(
  request: Request,
  segments: readonly string[],
  deps: ProxyDependencies = {},
): Promise<Response> {
  const requestHeaders = copyRequestHeaders(request.headers);
  const requestId = requestHeaders.get("x-request-id") ?? crypto.randomUUID();
  const baseUrl = deps.baseUrl ?? "http://127.0.0.1:8000";

  if (hasUnsafeRawPath(request.url)) {
    return jsonErrorResponse(400, "VALIDATION_ERROR", "Invalid API path.", requestId);
  }

  let reqUrl: URL;
  try {
    reqUrl = new URL(request.url);
  } catch {
    return jsonErrorResponse(400, "VALIDATION_ERROR", "Invalid API path.", requestId);
  }

  const targetUrl = buildUpstreamUrl(baseUrl, segments, reqUrl.search);
  if (targetUrl === null) {
    return jsonErrorResponse(400, "VALIDATION_ERROR", "Invalid API path.", requestId);
  }

  const method = request.method.toUpperCase();
  const maxRequestBytes = deps.maxRequestBytes ?? DEFAULT_MAX_REQUEST_BYTES;
  const maxResponseBytes = deps.maxResponseBytes ?? DEFAULT_MAX_RESPONSE_BYTES;
  const timeoutMs = deps.timeoutMs ?? DEFAULT_TIMEOUT_MS;

  let body: Uint8Array<ArrayBuffer> | undefined;
  if (!BODYLESS_METHODS.has(method)) {
    // Fast-fail via Content-Length when present, then ALWAYS enforce streaming cap.
    const declaredLength = parseContentLengthHeader(request.headers);
    if (declaredLength !== null && declaredLength > maxRequestBytes) {
      return jsonErrorResponse(
        413,
        "PAYLOAD_TOO_LARGE",
        "Request body exceeds the allowed size limit.",
        requestId,
      );
    }

    const readResult = await readStreamWithLimit(request.body, maxRequestBytes);
    if (!readResult.ok) {
      if (readResult.tooLarge) {
        return jsonErrorResponse(
          413,
          "PAYLOAD_TOO_LARGE",
          "Request body exceeds the allowed size limit.",
          requestId,
        );
      }
      return jsonErrorResponse(
        400,
        "VALIDATION_ERROR",
        "Unable to read request body.",
        requestId,
      );
    }
    body = readResult.bytes;
    if (body !== undefined) {
      requestHeaders.set("content-length", String(body.byteLength));
    }
  }

  const fetchImpl = deps.fetchImpl ?? fetch;
  const controller = new AbortController();
  let timedOut = false;

  const onClientAbort = () => controller.abort();
  if (request.signal) {
    if (request.signal.aborted) {
      return jsonErrorResponse(502, "BAD_GATEWAY", "Request was aborted.", requestId);
    }
    request.signal.addEventListener("abort", onClientAbort, { once: true });
  }

  const timer = setTimeout(() => {
    timedOut = true;
    controller.abort();
  }, timeoutMs);

  try {
    const upstreamResponse = await fetchImpl(targetUrl, {
      method,
      headers: requestHeaders,
      body,
      redirect: "manual",
      cache: "no-store",
      signal: controller.signal,
    });

    const responseHeaders = copyResponseHeaders(upstreamResponse.headers, targetUrl.origin);
    if (!responseHeaders.has("x-request-id")) {
      responseHeaders.set("x-request-id", requestId);
    }
    if (
      targetUrl.pathname === "/api/v1/auth" ||
      targetUrl.pathname.startsWith("/api/v1/auth/")
    ) {
      // Never allow browser/intermediary caching of auth responses (H-5).
      responseHeaders.set("cache-control", "no-store");
      responseHeaders.set("pragma", "no-cache");
    }

    if (method === "HEAD" || NULL_BODY_STATUSES.has(upstreamResponse.status)) {
      if (upstreamResponse.body) {
        await upstreamResponse.body.cancel().catch(() => undefined);
      }
      return new Response(null, {
        status: upstreamResponse.status,
        headers: responseHeaders,
      });
    }

    const declaredRespLength = parseContentLengthHeader(upstreamResponse.headers);
    if (declaredRespLength !== null && declaredRespLength > maxResponseBytes) {
      if (upstreamResponse.body) {
        await upstreamResponse.body.cancel().catch(() => undefined);
      }
      return jsonErrorResponse(
        502,
        "BAD_GATEWAY",
        "The upstream response exceeded the permitted size limit.",
        requestId,
      );
    }

    const respRead = await readStreamWithLimit(upstreamResponse.body, maxResponseBytes);
    if (!respRead.ok) {
      return jsonErrorResponse(
        502,
        "BAD_GATEWAY",
        "The upstream response could not be safely read.",
        requestId,
      );
    }

    return new Response(respRead.bytes ?? null, {
      status: upstreamResponse.status,
      headers: responseHeaders,
    });
  } catch {
    if (timedOut) {
      return jsonErrorResponse(
        504,
        "GATEWAY_TIMEOUT",
        "The API service took too long to respond.",
        requestId,
      );
    }
    return jsonErrorResponse(
      502,
      "BAD_GATEWAY",
      "The API service is temporarily unavailable.",
      requestId,
    );
  } finally {
    clearTimeout(timer);
    if (request.signal) {
      request.signal.removeEventListener("abort", onClientAbort);
    }
  }
}
