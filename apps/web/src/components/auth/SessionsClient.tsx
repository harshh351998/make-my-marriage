"use client";

import { LogOut, ShieldCheck, Trash2 } from "lucide-react";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";
import { useAuth } from "@/components/auth/AuthProvider";
import {
  Alert,
  Button,
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
  Spinner,
  useToast,
} from "@/components/ui";
import { ApiClientError, apiFetch } from "@/lib/api-client";

interface SessionItem {
  id: string;
  created_at: string;
  last_seen_at: string;
  idle_expires_at: string;
  absolute_expires_at: string;
  is_current: boolean;
}

function formatLocalDateTime(iso: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) {
    return iso;
  }
  return date.toLocaleString(undefined, {
    dateStyle: "medium",
    timeStyle: "short",
  });
}

export function SessionsClient() {
  const router = useRouter();
  const { status, refresh, clearLocalAuth } = useAuth();
  const { showToast } = useToast();

  const [sessions, setSessions] = useState<SessionItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [confirmRevokeId, setConfirmRevokeId] = useState<string | null>(null);
  const [confirmLogoutAll, setConfirmLogoutAll] = useState(false);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [busyAll, setBusyAll] = useState(false);
  const intentionalSignOutRef = useRef(false);
  const verifiedProbeRef = useRef(false);

  const loadSessions = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await apiFetch<SessionItem[]>("/auth/sessions", { method: "GET" });
      setSessions(res.data);
    } catch (err) {
      if (err instanceof ApiClientError && err.status === 401) {
        clearLocalAuth();
        router.replace("/auth/login?next=/settings/sessions&reason=expired");
        return;
      }
      setError("Unable to load active sessions right now.");
    } finally {
      setLoading(false);
    }
  }, [clearLocalAuth, router]);

  useEffect(() => {
    if (intentionalSignOutRef.current) {
      return;
    }
    if (status === "unauthenticated") {
      // L-05: protected route probes /auth/me once directly even if CSRF cookie was absent.
      if (!verifiedProbeRef.current) {
        verifiedProbeRef.current = true;
        const timer = window.setTimeout(() => {
          void refresh().then((res) => {
            if (res === "unauthenticated" && !intentionalSignOutRef.current) {
              router.replace("/auth/login?next=/settings/sessions&reason=expired");
            }
          });
        }, 0);
        return () => window.clearTimeout(timer);
      }
      router.replace("/auth/login?next=/settings/sessions&reason=expired");
      return;
    }
    if (status === "error") {
      const timer = window.setTimeout(() => {
        setLoading(false);
        setError("Unable to verify your session right now. Please retry.");
      }, 0);
      return () => window.clearTimeout(timer);
    }
    if (status === "authenticated") {
      verifiedProbeRef.current = true;
      const timer = window.setTimeout(() => {
        void loadSessions();
      }, 0);
      return () => window.clearTimeout(timer);
    }
  }, [status, loadSessions, refresh, router]);

  async function revokeOne(target: SessionItem) {
    setBusyId(target.id);
    setError(null);
    setNotice(null);
    try {
      await apiFetch<{ revoked: boolean }>(`/auth/sessions/${encodeURIComponent(target.id)}`, {
        method: "DELETE",
      });
      setConfirmRevokeId(null);
      if (target.is_current) {
        intentionalSignOutRef.current = true;
        clearLocalAuth();
        router.replace("/auth/login?reason=signed_out");
        return;
      }
      setSessions((prev) => prev.filter((item) => item.id !== target.id));
      setNotice("Session revoked.");
      showToast({ variant: "success", message: "Session revoked." });
    } catch (err) {
      if (err instanceof ApiClientError && err.status === 401) {
        clearLocalAuth();
        router.replace("/auth/login?next=/settings/sessions&reason=expired");
        return;
      }
      setError(
        err instanceof ApiClientError
          ? err.message
          : "Unable to revoke session right now.",
      );
    } finally {
      setBusyId(null);
    }
  }

  async function signOutAll() {
    setBusyAll(true);
    setError(null);
    setNotice(null);
    try {
      await apiFetch<{ revoked_count: number }>("/auth/logout-all", {
        method: "POST",
      });
      intentionalSignOutRef.current = true;
      clearLocalAuth();
      router.replace("/auth/login?reason=signed_out");
    } catch (err) {
      if (err instanceof ApiClientError && err.status === 401) {
        clearLocalAuth();
        router.replace("/auth/login?next=/settings/sessions&reason=expired");
        return;
      }
      setError(
        err instanceof ApiClientError
          ? err.message
          : "Unable to sign out of all sessions right now.",
      );
    } finally {
      setBusyAll(false);
    }
  }

  if (status === "loading" || loading) {
    return (
      <Card variant="elevated">
        <CardContent className="flex items-center justify-center gap-3 py-12 text-sm text-on-surface-variant">
          <Spinner className="h-5 w-5" />
          <span>Checking active sessions...</span>
        </CardContent>
      </Card>
    );
  }

  return (
    <div className="space-y-6">
      {notice ? (
        <Alert variant="success" title="Updated">
          {notice}
        </Alert>
      ) : null}

      {error ? (
        <Alert variant="error" title="Could not load sessions">
          <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
            <span>{error}</span>
            <Button
              variant="secondary"
              size="sm"
              onClick={() => void (status === "error" ? refresh() : loadSessions())}
            >
              Retry
            </Button>
          </div>
        </Alert>
      ) : null}

      <Card variant="elevated">
        <CardHeader className="flex flex-col gap-4 sm:flex-row sm:items-start sm:justify-between">
          <div>
            <p className="font-mono text-[11px] uppercase tracking-[0.16em] text-antique-gold">
              Account Security
            </p>
            <CardTitle className="mt-2 flex items-center gap-2.5 text-[28px]">
              <ShieldCheck className="h-5 w-5 text-deep-burgundy" aria-hidden="true" />
              <span>Active Sessions</span>
            </CardTitle>
            <CardDescription>
              Sessions expire automatically after 12 hours of inactivity or 7 days total.
            </CardDescription>
          </div>

          {sessions.length > 0 && !confirmLogoutAll ? (
            <Button
              variant="secondary"
              size="sm"
              onClick={() => setConfirmLogoutAll(true)}
              disabled={busyAll}
            >
              <span className="inline-flex items-center gap-1.5">
                <LogOut className="h-4 w-4" aria-hidden="true" />
                <span>Sign out of all devices</span>
              </span>
            </Button>
          ) : null}
        </CardHeader>

        <CardContent className="space-y-4">
          {confirmLogoutAll ? (
            <Alert variant="info" title="Sign out of all devices?">
              <div className="mt-2 flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
                <span>
                  This closes your current session and every other active session
                  immediately.
                </span>
                <div className="flex shrink-0 gap-2">
                  <Button
                    variant="primary"
                    size="sm"
                    onClick={() => void signOutAll()}
                    disabled={busyAll}
                  >
                    {busyAll ? "Signing out..." : "Confirm sign out all"}
                  </Button>
                  <Button
                    variant="secondary"
                    size="sm"
                    onClick={() => setConfirmLogoutAll(false)}
                    disabled={busyAll}
                  >
                    Cancel
                  </Button>
                </div>
              </div>
            </Alert>
          ) : null}

          {sessions.length === 0 ? (
            <p className="rounded-xl border border-outline/80 bg-surface-container-low px-5 py-8 text-center text-sm text-on-surface-variant">
              No active sessions were returned.
            </p>
          ) : (
            <ul className="divide-y divide-outline/70 rounded-xl border border-outline/80 bg-surface-container-lowest">
              {sessions.map((item) => {
                const isConfirming = confirmRevokeId === item.id;
                const isBusy = busyId === item.id;
                return (
                  <li
                    key={item.id}
                    className="flex flex-col gap-4 p-5 sm:flex-row sm:items-center sm:justify-between"
                  >
                    <div className="space-y-1.5">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="font-serif text-[20px] font-semibold text-midnight-charcoal">
                          {item.is_current ? "Current browser session" : "Browser session"}
                        </span>
                        {item.is_current ? (
                          <span className="rounded-full border border-antique-gold/65 bg-surface-container-low px-2.5 py-0.5 font-mono text-[10px] uppercase tracking-[0.1em] text-deep-burgundy">
                            Current
                          </span>
                        ) : null}
                      </div>
                      <dl className="grid grid-cols-1 gap-x-6 gap-y-1 text-xs text-on-surface-variant sm:grid-cols-2">
                        <div>
                          <dt className="inline font-medium text-midnight-charcoal">
                            Started:{" "}
                          </dt>
                          <dd className="inline">{formatLocalDateTime(item.created_at)}</dd>
                        </div>
                        <div>
                          <dt className="inline font-medium text-midnight-charcoal">
                            Last active:{" "}
                          </dt>
                          <dd className="inline">{formatLocalDateTime(item.last_seen_at)}</dd>
                        </div>
                        <div>
                          <dt className="inline font-medium text-midnight-charcoal">
                            Idle expiry:{" "}
                          </dt>
                          <dd className="inline">{formatLocalDateTime(item.idle_expires_at)}</dd>
                        </div>
                        <div>
                          <dt className="inline font-medium text-midnight-charcoal">
                            Max expiry:{" "}
                          </dt>
                          <dd className="inline">{formatLocalDateTime(item.absolute_expires_at)}</dd>
                        </div>
                      </dl>
                    </div>

                    <div className="flex shrink-0 items-center gap-2">
                      {isConfirming ? (
                        <>
                          <Button
                            variant="primary"
                            size="sm"
                            onClick={() => void revokeOne(item)}
                            disabled={isBusy}
                          >
                            {isBusy ? "Revoking..." : "Confirm"}
                          </Button>
                          <Button
                            variant="secondary"
                            size="sm"
                            onClick={() => setConfirmRevokeId(null)}
                            disabled={isBusy}
                          >
                            Cancel
                          </Button>
                        </>
                      ) : (
                        <Button
                          variant="secondary"
                          size="sm"
                          onClick={() => setConfirmRevokeId(item.id)}
                          disabled={isBusy || busyAll}
                        >
                          <span className="inline-flex items-center gap-1.5">
                            <Trash2 className="h-4 w-4" aria-hidden="true" />
                            <span>{item.is_current ? "Sign out" : "Revoke"}</span>
                          </span>
                        </Button>
                      )}
                    </div>
                  </li>
                );
              })}
            </ul>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
