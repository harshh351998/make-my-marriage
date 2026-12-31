/**
 * Strictly validate relative in-app redirect targets (OD-05 / M-05).
 * Prevents open redirects and auth-route redirect loops.
 */
const DISALLOWED_NEXT_PREFIXES = [
  "/auth/login",
  "/auth/logout",
  "/auth/register",
  "/auth/forgot-password",
  "/auth/reset-password",
  "/auth/verify-email",
] as const;

export function resolveSafeNextPath(
  candidate: string | null | undefined,
  fallback = "/settings/sessions",
): string {
  if (!candidate) {
    return fallback;
  }
  const trimmed = candidate.trim();
  if (
    !trimmed.startsWith("/") ||
    trimmed.startsWith("//") ||
    trimmed.includes("\\") ||
    trimmed.includes("://") ||
    /%5c/i.test(trimmed) ||
    /[\x00-\x1f\x7f]/.test(trimmed)
  ) {
    return fallback;
  }
  try {
    const base = "http://localhost";
    const parsed = new URL(trimmed, base);
    if (parsed.origin !== base || !parsed.pathname.startsWith("/")) {
      return fallback;
    }
    const lowerPath = parsed.pathname.toLowerCase();
    if (
      DISALLOWED_NEXT_PREFIXES.some(
        (prefix) => lowerPath === prefix || lowerPath.startsWith(`${prefix}/`),
      )
    ) {
      return fallback;
    }
    return `${parsed.pathname}${parsed.search}${parsed.hash}`;
  } catch {
    return fallback;
  }
}
