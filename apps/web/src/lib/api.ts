/** Server-side API configuration; never expose credentials to browser bundles. */
export function getApiBaseUrl(): string {
  return process.env.API_INTERNAL_BASE_URL ?? "http://127.0.0.1:8000";
}
