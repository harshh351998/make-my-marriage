/**
 * Browser-safe typed API client for same-origin `/api/v1/*` requests.
 * Contains zero server environment variables or internal backend URLs.
 */

export interface ApiMeta {
  request_id?: string;
  page?: number;
  page_size?: number;
  total_items?: number;
  total_pages?: number;
}

export interface ApiErrorDetail {
  field?: string;
  message: string;
}

export interface ApiErrorPayload {
  code: string;
  message: string;
  details?: ApiErrorDetail[];
}

export interface ApiSuccessEnvelope<T> {
  success: true;
  data: T;
  meta: ApiMeta;
}

export interface ApiErrorEnvelope {
  success: false;
  error: ApiErrorPayload;
  meta: ApiMeta;
}

export type ApiEnvelope<T> = ApiSuccessEnvelope<T> | ApiErrorEnvelope;

export class ApiClientError extends Error {
  readonly status: number;
  readonly code: string;
  readonly details: ApiErrorDetail[];
  readonly requestId?: string;

  constructor(
    status: number,
    code: string,
    message: string,
    details: ApiErrorDetail[] = [],
    requestId?: string,
  ) {
    super(message);
    this.name = "ApiClientError";
    this.status = status;
    this.code = code;
    this.details = details;
    this.requestId = requestId;
  }
}

const CSRF_COOKIE_CANDIDATES = ["__Host-mmm_csrf", "mmm_csrf"] as const;
const MUTATING_METHODS = new Set(["POST", "PATCH", "PUT", "DELETE"]);
const DEFAULT_CLIENT_TIMEOUT_MS = 15_000;

export function readCsrfTokenFromCookieString(cookieHeader: string): string | null {
  if (!cookieHeader) {
    return null;
  }
  const pairs = cookieHeader.split(";");
  for (const name of CSRF_COOKIE_CANDIDATES) {
    const prefix = `${name}=`;
    for (const pair of pairs) {
      const trimmed = pair.trim();
      if (trimmed.startsWith(prefix)) {
        const rawValue = trimmed.slice(prefix.length);
        if (!rawValue) {
          return null;
        }
        try {
          return decodeURIComponent(rawValue);
        } catch {
          return null;
        }
      }
    }
  }
  return null;
}

export function readCsrfTokenFromDocument(): string | null {
  if (typeof document === "undefined" || !document.cookie) {
    return null;
  }
  return readCsrfTokenFromCookieString(document.cookie);
}

export function normalizeClientApiPath(path: string): string {
  const trimmed = path.trim();
  if (
    !trimmed ||
    trimmed.includes("://") ||
    trimmed.startsWith("//") ||
    trimmed.includes("\\") ||
    trimmed.includes("\0")
  ) {
    throw new ApiClientError(400, "VALIDATION_ERROR", "Invalid API path.");
  }

  const normalized = trimmed.startsWith("/") ? trimmed : `/${trimmed}`;
  const pathPart = normalized.split(/[?#]/, 1)[0] ?? "";
  if (/(^|\/|%2f|%5c)\.\.(\/|%2f|%5c|$)/i.test(pathPart) || /%2e%2e/i.test(pathPart)) {
    throw new ApiClientError(400, "VALIDATION_ERROR", "Invalid API path.");
  }

  return normalized.startsWith("/api/v1/") || normalized === "/api/v1"
    ? normalized
    : `/api/v1${normalized}`;
}

export interface ApiFetchOptions extends Omit<RequestInit, "body"> {
  json?: unknown;
  body?: BodyInit | null;
  timeoutMs?: number;
  fetchImpl?: typeof fetch;
}

export async function apiFetch<T>(
  path: string,
  options: ApiFetchOptions = {},
): Promise<ApiSuccessEnvelope<T>> {
  const url = normalizeClientApiPath(path);
  const {
    json,
    body: rawBody,
    timeoutMs = DEFAULT_CLIENT_TIMEOUT_MS,
    fetchImpl = fetch,
    signal: callerSignal,
    ...restOptions
  } = options;

  const method = (restOptions.method ?? "GET").toUpperCase();
  const headers = new Headers(restOptions.headers);
  headers.set("Accept", "application/json");

  let body: BodyInit | null | undefined = rawBody;
  if (json !== undefined) {
    headers.set("Content-Type", "application/json");
    body = JSON.stringify(json);
  }

  if (MUTATING_METHODS.has(method) && !headers.has("X-CSRF-Token")) {
    const csrf = readCsrfTokenFromDocument();
    if (csrf) {
      headers.set("X-CSRF-Token", csrf);
    }
  }

  const controller = new AbortController();
  let timedOut = false;
  const onCallerAbort = () => controller.abort();
  if (callerSignal) {
    if (callerSignal.aborted) {
      throw new ApiClientError(0, "REQUEST_ABORTED", "The request was cancelled.");
    }
    callerSignal.addEventListener("abort", onCallerAbort, { once: true });
  }
  const timer = setTimeout(() => {
    timedOut = true;
    controller.abort();
  }, timeoutMs);

  let response: Response;
  try {
    response = await fetchImpl(url, {
      ...restOptions,
      method,
      headers,
      body,
      credentials: "same-origin",
      cache: restOptions.cache ?? "no-store",
      signal: controller.signal,
    });
  } catch {
    if (timedOut) {
      throw new ApiClientError(504, "GATEWAY_TIMEOUT", "The request timed out.");
    }
    throw new ApiClientError(
      502,
      "NETWORK_ERROR",
      "Unable to reach the service. Please try again.",
    );
  } finally {
    clearTimeout(timer);
    if (callerSignal) {
      callerSignal.removeEventListener("abort", onCallerAbort);
    }
  }

  const requestId = response.headers.get("x-request-id") ?? undefined;
  let payload: unknown = null;
  const contentType = response.headers.get("content-type") ?? "";
  if (response.status !== 204 && contentType.includes("application/json")) {
    try {
      payload = await response.json();
    } catch {
      throw new ApiClientError(
        response.status || 502,
        "INVALID_RESPONSE",
        "Received an invalid response from the service.",
        [],
        requestId,
      );
    }
  }

  if (isApiEnvelope<T>(payload)) {
    if (response.ok && payload.success) {
      return payload;
    }
    if (!payload.success) {
      throw new ApiClientError(
        response.status,
        payload.error.code,
        payload.error.message,
        payload.error.details ?? [],
        payload.meta?.request_id ?? requestId,
      );
    }
  }

  if (!response.ok) {
    throw new ApiClientError(
      response.status,
      "INTERNAL_ERROR",
      "An unexpected error occurred while contacting the service.",
      [],
      requestId,
    );
  }

  return {
    success: true,
    data: payload as T,
    meta: { request_id: requestId },
  };
}

function isApiEnvelope<T>(value: unknown): value is ApiEnvelope<T> {
  if (typeof value !== "object" || value === null) {
    return false;
  }
  const candidate = value as Record<string, unknown>;
  if (candidate.success === true && "data" in candidate) {
    return true;
  }
  if (
    candidate.success === false &&
    typeof candidate.error === "object" &&
    candidate.error !== null &&
    "code" in (candidate.error as Record<string, unknown>) &&
    "message" in (candidate.error as Record<string, unknown>)
  ) {
    return true;
  }
  return false;
}
