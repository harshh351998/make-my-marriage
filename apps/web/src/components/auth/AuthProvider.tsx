"use client";

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { ApiClientError, apiFetch, readCsrfTokenFromDocument } from "@/lib/api-client";

export interface AuthMeData {
  id: string;
  account_status: string;
  email_verified: boolean;
  session_id: string;
  idle_expires_at: string;
  absolute_expires_at: string;
}

export type AuthStatus = "loading" | "authenticated" | "unauthenticated" | "error";
export type AuthRefreshResult = "authenticated" | "unauthenticated" | "error";

const AUTH_CHANNEL_NAME = "mmm_auth_state";
type AuthBroadcastMessage = { type: "signed_in" | "signed_out" };

interface AuthContextValue {
  status: AuthStatus;
  user: AuthMeData | null;
  refresh: () => Promise<AuthRefreshResult>;
  notifySignedIn: () => void;
  clearLocalAuth: (options?: { broadcast?: boolean }) => void;
}

const AuthContext = createContext<AuthContextValue>({
  status: "loading",
  user: null,
  refresh: async () => "unauthenticated",
  notifySignedIn: () => undefined,
  clearLocalAuth: () => undefined,
});

/**
 * Lightweight client mirror of server-verified `/api/v1/auth/me`.
 * Never treated as the security authority; FastAPI enforces all auth rules.
 *
 * - M-03: distinguishes genuine 401 ("unauthenticated") from transient errors ("error").
 * - M-04: syncs sign-in / sign-out across tabs via BroadcastChannel (no tokens/credentials).
 * - L-05: skips initial public-page probe when no non-HttpOnly CSRF cookie hint exists
 *   (protected pages like /settings/sessions still call refresh() unconditionally).
 */
export function AuthProvider({ children }: { children: ReactNode }) {
  const [status, setStatus] = useState<AuthStatus>("loading");
  const [user, setUser] = useState<AuthMeData | null>(null);
  const channelRef = useRef<BroadcastChannel | null>(null);

  const clearLocalAuth = useCallback((options?: { broadcast?: boolean }) => {
    setUser(null);
    setStatus("unauthenticated");
    if (options?.broadcast !== false) {
      channelRef.current?.postMessage({ type: "signed_out" } satisfies AuthBroadcastMessage);
    }
  }, []);

  const notifySignedIn = useCallback(() => {
    channelRef.current?.postMessage({ type: "signed_in" } satisfies AuthBroadcastMessage);
  }, []);

  const refresh = useCallback(async (): Promise<AuthRefreshResult> => {
    try {
      const res = await apiFetch<AuthMeData>("/auth/me", { method: "GET" });
      setUser(res.data);
      setStatus("authenticated");
      return "authenticated";
    } catch (err) {
      if (err instanceof ApiClientError && err.status === 401) {
        setUser(null);
        setStatus("unauthenticated");
        return "unauthenticated";
      }
      setUser(null);
      setStatus("error");
      return "error";
    }
  }, []);

  useEffect(() => {
    let active = true;
    const hasHintCookie = readCsrfTokenFromDocument() !== null;
    if (!hasHintCookie) {
      const timer = window.setTimeout(() => {
        if (!active) return;
        setUser(null);
        setStatus("unauthenticated");
      }, 0);
      return () => {
        active = false;
        window.clearTimeout(timer);
      };
    }

    void (async () => {
      try {
        const res = await apiFetch<AuthMeData>("/auth/me", { method: "GET" });
        if (!active) return;
        setUser(res.data);
        setStatus("authenticated");
      } catch (err) {
        if (!active) return;
        setUser(null);
        if (err instanceof ApiClientError && err.status === 401) {
          setStatus("unauthenticated");
        } else {
          setStatus("error");
        }
      }
    })();

    return () => {
      active = false;
    };
  }, []);

  useEffect(() => {
    if (typeof BroadcastChannel === "undefined") {
      return;
    }
    const channel = new BroadcastChannel(AUTH_CHANNEL_NAME);
    channelRef.current = channel;
    channel.onmessage = (event: MessageEvent<AuthBroadcastMessage>) => {
      const kind = event.data?.type;
      if (kind === "signed_out") {
        setUser(null);
        setStatus("unauthenticated");
      } else if (kind === "signed_in") {
        void refresh();
      }
    };
    return () => {
      channel.close();
      channelRef.current = null;
    };
  }, [refresh]);

  const value = useMemo<AuthContextValue>(
    () => ({ status, user, refresh, notifySignedIn, clearLocalAuth }),
    [status, user, refresh, notifySignedIn, clearLocalAuth],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthContextValue {
  return useContext(AuthContext);
}
