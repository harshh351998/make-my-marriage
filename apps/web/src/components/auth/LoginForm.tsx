"use client";

import { Mail } from "lucide-react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useState, type FormEvent } from "react";
import { useAuth } from "@/components/auth/AuthProvider";
import { resolveSafeNextPath } from "@/components/auth/safe-next";
import { Alert, Button, Input, PasswordInput, Spinner } from "@/components/ui";
import { ApiClientError, apiFetch } from "@/lib/api-client";

interface LoginApiResponse {
  user: {
    id: string;
    account_status: string;
    email_verified: boolean;
  };
}

export function LoginForm() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const { refresh, notifySignedIn } = useAuth();

  const nextPath = resolveSafeNextPath(searchParams.get("next"));
  const reason = searchParams.get("reason");

  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);
  const [fieldErrors, setFieldErrors] = useState<{ email?: string; password?: string }>({});

  async function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const errors: { email?: string; password?: string } = {};
    const trimmedEmail = email.trim();

    if (!trimmedEmail) {
      errors.email = "Enter your email address.";
    } else if (!/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(trimmedEmail)) {
      errors.email = "Enter a valid email address.";
    }
    if (!password) {
      errors.password = "Enter your passphrase.";
    }

    setFieldErrors(errors);
    setFormError(null);
    if (Object.keys(errors).length > 0) {
      return;
    }

    setSubmitting(true);
    try {
      await apiFetch<LoginApiResponse>("/auth/login", {
        method: "POST",
        json: { email: trimmedEmail, password },
      });
      const result = await refresh();
      if (result === "authenticated") {
        notifySignedIn();
        router.replace(nextPath);
        return;
      }
      if (result === "error") {
        setFormError(
          "Signed in, but we could not verify your session right now. Please refresh.",
        );
        return;
      }
      setFormError("Unable to complete sign-in. Please try again.");
    } catch (err) {
      if (err instanceof ApiClientError) {
        if (err.status === 429) {
          setFormError("Too many sign-in attempts. Please wait and try again.");
        } else if (err.status === 401) {
          setFormError("Invalid email or password.");
        } else {
          setFormError(err.message);
        }
      } else {
        setFormError("Unable to sign in right now. Please try again.");
      }
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <form onSubmit={onSubmit} noValidate className="space-y-4">
      {reason === "expired" ? (
        <Alert variant="info" title="Session ended">
          Your session expired or was signed out. Please sign in again to continue.
        </Alert>
      ) : null}
      {reason === "reset" ? (
        <Alert variant="success" title="Passphrase updated">
          Sign in with your new passphrase. Previous sessions have been closed.
        </Alert>
      ) : null}
      {reason === "signed_out" ? (
        <Alert variant="success" title="Signed out">
          You have been safely signed out.
        </Alert>
      ) : null}

      {formError ? (
        <Alert variant="error" title="Unable to sign in">
          {formError}
        </Alert>
      ) : null}

      <Input
        id="login-email"
        name="email"
        type="email"
        label="Email address"
        autoComplete="email"
        placeholder="name@example.com"
        value={email}
        onBlur={() => {
          const trimmed = email.trim();
          const msg = !trimmed
            ? "Enter your email address."
            : !/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(trimmed)
              ? "Enter a valid email address."
              : undefined;
          setFieldErrors((prev) => ({ ...prev, email: msg }));
        }}
        onChange={(e) => {
          setEmail(e.target.value);
          if (fieldErrors.email) {
            setFieldErrors((prev) => ({ ...prev, email: undefined }));
          }
        }}
        error={fieldErrors.email}
        leftIcon={<Mail className="h-4 w-4" aria-hidden="true" />}
        disabled={submitting}
      />

      <div className="space-y-1">
        <PasswordInput
          id="login-password"
          name="password"
          label="Passphrase"
          autoComplete="current-password"
          placeholder="Enter your passphrase"
          value={password}
          onChange={(e) => {
            setPassword(e.target.value);
            if (fieldErrors.password) {
              setFieldErrors((prev) => ({ ...prev, password: undefined }));
            }
          }}
          error={fieldErrors.password}
          disabled={submitting}
        />
        <div className="flex justify-end pt-1">
          <Link
            href="/auth/forgot-password"
            className="text-xs text-deep-burgundy underline underline-offset-4 hover:text-deep-burgundy-hover"
          >
            Forgot password?
          </Link>
        </div>
      </div>

      <Button type="submit" size="lg" className="w-full" disabled={submitting}>
        {submitting ? (
          <span className="inline-flex items-center gap-2">
            <Spinner className="h-4 w-4" />
            <span>Signing in...</span>
          </span>
        ) : (
          "Sign In"
        )}
      </Button>
    </form>
  );
}
