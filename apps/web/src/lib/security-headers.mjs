/**
 * Pure security-header builder shared by `next.config.mjs` and unit tests (H-6).
 *
 * CSP notes:
 * - Production omits `'unsafe-eval'` while keeping `'unsafe-inline'` in `script-src`
 *   and `style-src` so Next.js 16 App Router static pages (`○`) and Motion inline
 *   styles remain operational without dynamic per-request middleware nonces.
 *   Follow-up hardening before public production: migrate `script-src` to nonces.
 * - `upgrade-insecure-requests` and `Strict-Transport-Security` are emitted ONLY
 *   when running a production build with explicit HTTPS deployment enabled
 *   (`MMM_ENABLE_HSTS=true` or `MMM_WEB_ORIGIN` beginning with `https://`), so
 *   local `http://localhost` development and HTTP `next start` tests stay intact.
 */

export function isHttpsDeployment(env = process.env) {
  const isProd = env.NODE_ENV === "production";
  if (!isProd) {
    return false;
  }
  const explicit = String(env.MMM_ENABLE_HSTS ?? "").trim().toLowerCase();
  if (explicit === "true") {
    return true;
  }
  if (explicit === "false") {
    return false;
  }
  const origin = String(env.MMM_WEB_ORIGIN ?? "").trim().toLowerCase();
  return origin.startsWith("https://");
}

export function buildContentSecurityPolicy(env = process.env) {
  const isProd = env.NODE_ENV === "production";
  const httpsEnabled = isHttpsDeployment(env);

  const scriptSrc = isProd
    ? "script-src 'self' 'unsafe-inline'"
    : "script-src 'self' 'unsafe-inline' 'unsafe-eval'";
  const connectSrc = isProd
    ? "connect-src 'self'"
    : "connect-src 'self' ws: wss: http: https:";

  const directives = [
    "default-src 'self'",
    scriptSrc,
    "style-src 'self' 'unsafe-inline'",
    "img-src 'self' data: blob:",
    "font-src 'self' data:",
    connectSrc,
    "object-src 'none'",
    "base-uri 'self'",
    "form-action 'self'",
    "frame-ancestors 'none'",
  ];

  if (httpsEnabled) {
    directives.push("upgrade-insecure-requests");
  }
  return directives.join("; ");
}

export function buildGlobalSecurityHeaders(env = process.env) {
  const headers = [
    { key: "X-Content-Type-Options", value: "nosniff" },
    { key: "X-Frame-Options", value: "DENY" },
    { key: "Content-Security-Policy", value: buildContentSecurityPolicy(env) },
    {
      key: "Permissions-Policy",
      value: "camera=(), microphone=(), geolocation=()",
    },
    { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
  ];

  if (isHttpsDeployment(env)) {
    headers.push({
      key: "Strict-Transport-Security",
      value: "max-age=31536000; includeSubDomains",
    });
  }
  return headers;
}
