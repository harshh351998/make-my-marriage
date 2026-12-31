"use client";

import Link from "next/link";
import { useEffect, useRef, useState, type FormEvent } from "react";
import { useAuth } from "@/components/auth/AuthProvider";
import { Alert, Button, buttonClasses, PasswordInput, Spinner, useToast } from "@/components/ui";
import { ApiClientError, apiFetch } from "@/lib/api-client";

const TOKEN_FORMAT_RE = /^[A-Za-z0-9_-]{43}$/;

type TokenState = "reading" | "ready" | "missing_or_invalid" | "success";

interface ResetResponse {
  message: string;
}

function readAndStripFragmentToken(): string | null {
  if (typeof window === "undefined") {
    return null;
  }
  const rawHash = window.location.hash.startsWith("#")
    ? window.location.hash.slice(1)
    : window.location.hash;
  // OD-04: remove fragment immediately so it never lingers in URL bar or history.
  if (window.location.hash) {
    window.history.replaceState(null, "", window.location.pathname + window.location.search);
  }
  if (!rawHash) {
    return null;
  }
  const params = new URLSearchParams(rawHash);
  const candidate = params.get("token")?.trim() ?? "";
  if (!TOKEN_FORMAT_RE.test(candidate)) {
    return null;
  }
  return candidate;
}

export function ResetPasswordClient() {
  const { clearLocalAuth } = useAuth();
  const { showToast } = useToast();
  const [tokenState, setTokenState] = useState<TokenState>("reading");
  const [token, setToken] = useState<string | null>(null);
  const hasReadFragmentRef = useRef(false);
  const cachedTokenRef = useRef<string | null>(null);
  const [newPassword, setNewPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);
  const [fieldErrors, setFieldErrors] = useState<{
    newPassword?: string;
    confirmPassword?: string;
  }>({});

  useEffect(() => {
    // H-01: cache in ref across React 19 Strict Mode double-mount so stripping
    // the fragment on mount #1 does not wipe the token before mount #2 reads it.
    if (!hasReadFragmentRef.current) {
      hasReadFragmentRef.current = true;
      cachedTokenRef.current = readAndStripFragmentToken();
    }
    const extracted = cachedTokenRef.current;
    const timer = window.setTimeout(() => {
      if (extracted) {
        setToken(extracted);
        setTokenState("ready");
      } else {
        setToken(null);
        setTokenState("missing_or_invalid");
      }
    }, 0);
    return () => window.clearTimeout(timer);
  }, []);

  async function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!token) {
      setTokenState("missing_or_invalid");
      return;
    }

    const errors: { newPassword?: string; confirmPassword?: string } = {};
    if (!newPassword.trim()) {
      errors.newPassword = "Enter a new passphrase.";
    } else if (newPassword.length < 12) {
      errors.newPassword = "Passphrase must be at least 12 characters.";
    } else if (newPassword.length > 128) {
      errors.newPassword = "Passphrase must be at most 128 characters.";
    }
    if (confirmPassword !== newPassword) {
      errors.confirmPassword = "Passphrases do not match.";
    }

    setFieldErrors(errors);
    setFormError(null);
    if (Object.keys(errors).length > 0) {
      return;
    }

    setSubmitting(true);
    try {
      await apiFetch<ResetResponse>("/auth/password/reset", {
        method: "POST",
        json: { token, new_password: newPassword },
      });
      cachedTokenRef.current = null;
      setToken(null);
      setNewPassword("");
      setConfirmPassword("");
      clearLocalAuth();
      setTokenState("success");
      showToast({
        variant: "success",
        title: "Passphrase updated",
        message: "Passphrase updated. Previous sessions have been closed.",
      });
    } catch (err) {
      if (err instanceof ApiClientError) {
        if (err.code === "AUTH_TOKEN_INVALID" || err.status === 400) {
          cachedTokenRef.current = null;
          setToken(null);
          setTokenState("missing_or_invalid");
        } else if (err.status === 429) {
          setFormError("Too many attempts. Please wait and try again.");
        } else {
          setFormError(err.message);
        }
      } else {
        setFormError("Unable to reset your passphrase right now.");
      }
    } finally {
      setSubmitting(false);
    }
  }

  if (tokenState === "reading") {
    return (
      <div className="flex items-center justify-center gap-3 py-6 text-sm text-on-surface-variant">
        <Spinner className="h-4 w-4" />
        <span>Preparing reset form...</span>
      </div>
    );
  }

  if (tokenState === "success") {
    return (
      <div className="space-y-5">
        <Alert variant="success" title="Passphrase updated">
          Your passphrase has been changed and all previous sessions have been closed.
        </Alert>
        <Link
          href="/auth/login?reason=reset"
          className={buttonClasses({ variant: "primary", size: "lg", className: "w-full" })}
        >
          Sign In
        </Link>
      </div>
    );
  }

  if (tokenState === "missing_or_invalid") {
    return (
      <div className="space-y-5">
        <Alert variant="error" title="Reset link unavailable">
          This password reset link is invalid or has expired. Request a new link to
          continue.
        </Alert>
        <Link
          href="/auth/forgot-password"
          className={buttonClasses({ variant: "primary", size: "lg", className: "w-full" })}
        >
          Request New Reset Link
        </Link>
      </div>
    );
  }

  return (
    <form onSubmit={onSubmit} noValidate className="space-y-4">
      {formError ? (
        <Alert variant="error" title="Unable to reset passphrase">
          {formError}
        </Alert>
      ) : null}

      <PasswordInput
        id="reset-new-password"
        name="new_password"
        label="New passphrase"
        autoComplete="new-password"
        placeholder="12 to 128 characters"
        hint="Passphrases with spaces or Unicode characters are welcome."
        value={newPassword}
        onBlur={() => {
          const msg = !newPassword.trim()
            ? "Enter a new passphrase."
            : newPassword.length < 12
              ? "Passphrase must be at least 12 characters."
              : newPassword.length > 128
                ? "Passphrase must be at most 128 characters."
                : undefined;
          setFieldErrors((prev) => ({
            ...prev,
            newPassword: msg,
            confirmPassword:
              confirmPassword.length > 0
                ? confirmPassword !== newPassword
                  ? "Passphrases do not match."
                  : undefined
                : prev.confirmPassword,
          }));
        }}
        onChange={(e) => {
          const next = e.target.value;
          setNewPassword(next);
          if (fieldErrors.newPassword || fieldErrors.confirmPassword) {
            setFieldErrors((prev) => ({
              ...prev,
              newPassword: undefined,
              confirmPassword:
                confirmPassword.length > 0 && prev.confirmPassword
                  ? confirmPassword !== next
                    ? "Passphrases do not match."
                    : undefined
                  : prev.confirmPassword,
            }));
          }
        }}
        error={fieldErrors.newPassword}
        disabled={submitting}
      />

      <PasswordInput
        id="reset-confirm-password"
        name="confirm_password"
        label="Confirm new passphrase"
        autoComplete="new-password"
        placeholder="Re-enter your new passphrase"
        value={confirmPassword}
        onBlur={() => {
          const msg =
            confirmPassword !== newPassword ? "Passphrases do not match." : undefined;
          setFieldErrors((prev) => ({ ...prev, confirmPassword: msg }));
        }}
        onChange={(e) => {
          setConfirmPassword(e.target.value);
          if (fieldErrors.confirmPassword) {
            setFieldErrors((prev) => ({ ...prev, confirmPassword: undefined }));
          }
        }}
        error={fieldErrors.confirmPassword}
        disabled={submitting}
      />

      <Button type="submit" size="lg" className="w-full" disabled={submitting}>
        {submitting ? (
          <span className="inline-flex items-center gap-2">
            <Spinner className="h-4 w-4" />
            <span>Updating passphrase...</span>
          </span>
        ) : (
          "Update Passphrase"
        )}
      </Button>
    </form>
  );
}
