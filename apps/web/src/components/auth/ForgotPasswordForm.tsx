"use client";

import { Mail } from "lucide-react";
import Link from "next/link";
import { useEffect, useState, type FormEvent } from "react";
import { ResendCountdown } from "@/components/auth/ResendCountdown";
import { Alert, Button, buttonClasses, Input, Spinner, useToast } from "@/components/ui";
import { ApiClientError, apiFetch } from "@/lib/api-client";

const RESEND_COOLDOWN_SECONDS = 60;

interface GenericMessageResponse {
  message: string;
}

function validateForgotEmail(email: string): string | undefined {
  const trimmed = email.trim();
  if (!trimmed) {
    return "Enter your email address.";
  }
  if (!/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(trimmed)) {
    return "Enter a valid email address.";
  }
  return undefined;
}

export function ForgotPasswordForm() {
  const { showToast } = useToast();
  const [email, setEmail] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [fieldError, setFieldError] = useState<string | undefined>(undefined);
  const [submittedMessage, setSubmittedMessage] = useState<string | null>(null);
  const [cooldownSeconds, setCooldownSeconds] = useState(0);

  useEffect(() => {
    if (cooldownSeconds <= 0) {
      return;
    }
    const timer = window.setInterval(() => {
      setCooldownSeconds((prev) => (prev > 1 ? prev - 1 : 0));
    }, 1000);
    return () => window.clearInterval(timer);
  }, [cooldownSeconds]);

  async function requestReset() {
    const emailErr = validateForgotEmail(email);
    if (emailErr) {
      setFieldError(emailErr);
      return;
    }

    setFieldError(undefined);
    setError(null);
    setSubmitting(true);
    try {
      const res = await apiFetch<GenericMessageResponse>("/auth/password/forgot", {
        method: "POST",
        json: { email: email.trim() },
      });
      const wasResend = Boolean(submittedMessage);
      setSubmittedMessage(res.data.message);
      setCooldownSeconds(RESEND_COOLDOWN_SECONDS);
      if (wasResend) {
        showToast({
          variant: "info",
          message: "If the account is eligible, a new password reset link has been sent.",
        });
      }
    } catch (err) {
      if (err instanceof ApiClientError) {
        if (err.status === 429) {
          setError("Too many reset requests. Please try again later.");
        } else {
          setError(err.message);
        }
      } else {
        setError("Unable to process your request right now.");
      }
    } finally {
      setSubmitting(false);
    }
  }

  function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    void requestReset();
  }

  if (submittedMessage) {
    return (
      <div className="space-y-5">
        <Alert variant="success" title="Check your email">
          {submittedMessage}
        </Alert>
        <p className="text-xs leading-relaxed text-on-surface-variant">
          For security, reset links expire after 30 minutes and can only be used once.
        </p>
        {error ? (
          <Alert variant="error" title="Request could not be completed">
            {error}
          </Alert>
        ) : null}
        <ResendCountdown
          secondsRemaining={cooldownSeconds}
          loading={submitting}
          fullWidth
          label="Resend reset link"
          onResend={requestReset}
        />
        <Link
          href="/auth/login"
          className={buttonClasses({ variant: "primary", size: "lg", className: "w-full" })}
        >
          Return to Sign In
        </Link>
      </div>
    );
  }

  return (
    <form onSubmit={onSubmit} noValidate className="space-y-4">
      {error ? (
        <Alert variant="error" title="Request could not be completed">
          {error}
        </Alert>
      ) : null}

      <Input
        id="forgot-email"
        name="email"
        type="email"
        label="Email address"
        autoComplete="email"
        placeholder="name@example.com"
        value={email}
        onBlur={() => setFieldError(validateForgotEmail(email))}
        onChange={(e) => {
          setEmail(e.target.value);
          if (fieldError) setFieldError(undefined);
        }}
        error={fieldError}
        leftIcon={<Mail className="h-4 w-4" aria-hidden="true" />}
        disabled={submitting}
      />

      <Button type="submit" size="lg" className="w-full" disabled={submitting}>
        {submitting ? (
          <span className="inline-flex items-center gap-2">
            <Spinner className="h-4 w-4" />
            <span>Sending link...</span>
          </span>
        ) : (
          "Send Reset Link"
        )}
      </Button>
    </form>
  );
}
