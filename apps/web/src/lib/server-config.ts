import "server-only";

/**
 * Server-only API configuration.
 * Never import this module from a Client Component.
 */

const DEFAULT_INTERNAL_API_URL = "http://127.0.0.1:8000";

export function getApiBaseUrl(): string {
  const configured = process.env.API_INTERNAL_BASE_URL?.trim();
  const candidate = configured || DEFAULT_INTERNAL_API_URL;
  const parsed = new URL(candidate);
  if (parsed.protocol !== "http:" && parsed.protocol !== "https:") {
    throw new Error("API_INTERNAL_BASE_URL must use http or https.");
  }
  return parsed.toString().replace(/\/+$/, "");
}
