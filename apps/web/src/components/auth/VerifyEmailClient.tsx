"use client";

import { Mail } from "lucide-react";
import Link from "next/link";
import { useEffect, useRef, useState, type FormEvent } from "react";
import { AuthCard } from "@/components/auth/AuthCard";
import { maskEmailForDisplay } from "@/components/auth/mask-email";
import { ResendCountdown } from "@/components/auth/ResendCountdown";
import {
  Alert,
  Button,
  buttonClasses,
  Input,
  OtpInput,
  Spinner,
  useToast,
} from "@/components/ui";
import { ApiClientError, apiFetch } from "@/lib/api-client";

const EMAIL_PATTERN = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;
const OTP_PATTERN = /^\d{6}$/;
const TOKEN_FORMAT_RE = /^[A-Za-z0-9_-]{43}$/;
const RESEND_COOLDOWN_SECONDS = 60;

type VerifyStatus = "reading" | "verifying" | "success" | "invalid" | "missing";

interface VerifyResponseData {
  account_status: string;
  email_verified: boolean;
}

interface GenericAcceptedData {
  message: string;
}

function readAndStripFragmentToken(): string | null {
  if (typeof window === "undefined") {
    return null;
  }
  const rawHash = window.location.hash.startsWith("#")
    ? window.location.hash.slice(1)
    : window.location.hash;
  // OD-A05: strip URL fragment immediately so the token never lingers in browser bar/history.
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

export function VerifyEmailClient() {
  const { showToast } = useToast();
  const hasReadFragmentRef = useRef(false);
  const cachedTokenRef = useRef<string | null>(null);
  const verifyStartedRef = useRef(false);

  const [status, setStatus] = useState<VerifyStatus>("reading");
  const [errorMessage, setErrorMessage] = useState<string>(
    "This verification code or link is invalid, expired, or has already been used. Request a new code and verification link to continue.",
  );

  const [email, setEmail] = useState("");
  const [emailError, setEmailError] = useState<string | undefined>(undefined);
  const [otpCode, setOtpCode] = useState("");
  const [otpError, setOtpError] = useState<string | undefined>(undefined);
  const [verifyingOtp, setVerifyingOtp] = useState(false);

  const [cooldownSeconds, setCooldownSeconds] = useState(0);
  const [resending, setResending] = useState(false);
  const [resendMessage, setResendMessage] = useState<string | null>(null);

  useEffect(() => {
    if (cooldownSeconds <= 0) {
      return;
    }
    const timer = window.setInterval(() => {
      setCooldownSeconds((prev) => (prev > 1 ? prev - 1 : 0));
    }, 1000);
    return () => window.clearInterval(timer);
  }, [cooldownSeconds]);

  useEffect(() => {
    // React 19 Strict Mode safe: read and cache #token= once before clearing URL fragment.
    if (!hasReadFragmentRef.current) {
      hasReadFragmentRef.current = true;
      cachedTokenRef.current = readAndStripFragmentToken();
    }
    const extracted = cachedTokenRef.current;

    if (!extracted) {
      const timer = window.setTimeout(() => {
        setStatus("missing");
      }, 0);
      return () => window.clearTimeout(timer);
    }

    if (verifyStartedRef.current) {
      return;
    }
    verifyStartedRef.current = true;

    void (async () => {
      try {
        const res = await apiFetch<VerifyResponseData>("/auth/email/verify", {
          method: "POST",
          json: { token: extracted },
        });
        cachedTokenRef.current = null;
        if (res.data.email_verified && res.data.account_status === "ACTIVE") {
          setStatus("success");
          showToast({
            variant: "success",
            title: "Email verified",
            message: "Your email has been verified.",
          });
        } else {
          setStatus("invalid");
        }
      } catch (err) {
        cachedTokenRef.current = null;
        if (err instanceof ApiClientError) {
          if (err.status === 0 || err.status >= 500) {
            setErrorMessage(
              "We could not reach the service right now. Check your connection and try again.",
            );
          } else {
            setErrorMessage(
              "This verification code or link is invalid, expired, or has already been used. Request a new code and verification link to continue.",
            );
          }
        } else {
          setErrorMessage(
            "We could not reach the service right now. Check your connection and try again.",
          );
        }
        setStatus("invalid");
      }
    })();
  }, [showToast]);

  function validateEmailField(): string | undefined {
    const trimmed = email.trim();
    if (!trimmed) {
      return "Enter your email address.";
    }
    if (!EMAIL_PATTERN.test(trimmed)) {
      return "Enter a valid email address.";
    }
    return undefined;
  }

  async function handleVerifyOtp(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setResendMessage(null);
    const eErr = validateEmailField();
    const oErr = OTP_PATTERN.test(otpCode)
      ? undefined
      : "Enter the 6-digit verification code from your email.";
    setEmailError(eErr);
    setOtpError(oErr);
    if (eErr || oErr) {
      return;
    }

    setVerifyingOtp(true);
    try {
      const res = await apiFetch<VerifyResponseData>("/auth/email/verify-otp", {
        method: "POST",
        json: { email: email.trim(), otp_code: otpCode },
      });
      if (res.data.email_verified && res.data.account_status === "ACTIVE") {
        setOtpCode("");
        setStatus("success");
        showToast({
          variant: "success",
          title: "Email verified",
          message: "Your email has been verified.",
        });
      } else {
        setOtpCode("");
        setErrorMessage(
          "This verification code or link is invalid, expired, or has already been used. Request a new code and verification link to continue.",
        );
        setStatus("invalid");
      }
    } catch (err) {
      setOtpCode("");
      if (err instanceof ApiClientError) {
        if (err.status === 429) {
          setErrorMessage("Too many attempts. Please wait before trying again.");
        } else if (err.status === 400) {
          setErrorMessage(
            "This verification code or link is invalid, expired, or has already been used. Request a new code and verification link to continue.",
          );
        } else if (err.status === 0 || err.status >= 500) {
          setErrorMessage(
            "We could not reach the service right now. Check your connection and try again.",
          );
        } else {
          setErrorMessage(err.message);
        }
      } else {
        setErrorMessage(
          "We could not reach the service right now. Check your connection and try again.",
        );
      }
      setStatus("invalid");
    } finally {
      setVerifyingOtp(false);
    }
  }

  async function handleResend() {
    setResendMessage(null);
    const eErr = validateEmailField();
    setEmailError(eErr);
    if (eErr) {
      return;
    }
    setResending(true);
    try {
      const res = await apiFetch<GenericAcceptedData>("/auth/email/resend", {
        method: "POST",
        json: { email: email.trim() },
      });
      setOtpCode("");
      setCooldownSeconds(RESEND_COOLDOWN_SECONDS);
      setResendMessage(res.data.message);
      showToast({
        variant: "info",
        message: "If the account is eligible, a new verification code and link have been requested.",
      });
    } catch (err) {
      if (err instanceof ApiClientError) {
        setEmailError(
          err.status === 429
            ? "Too many resend requests. Please wait before trying again."
            : err.status === 0 || err.status >= 500
              ? "We could not reach the service right now. Check your connection and try again."
              : err.message,
        );
      } else {
        setEmailError(
          "We could not reach the service right now. Check your connection and try again.",
        );
      }
    } finally {
      setResending(false);
    }
  }

  const backFooter = (
    <Link
      href="/auth/register"
      className="text-deep-burgundy underline underline-offset-4 hover:text-deep-burgundy-hover"
    >
      Back to registration
    </Link>
  );

  if (status === "reading" || status === "verifying") {
    return (
      <AuthCard
        eyebrow="Email Verification"
        title="Check your inbox."
        description="Confirming your verification link."
        footer={backFooter}
      >
        <div className="flex flex-col items-center gap-3 py-6 text-deep-burgundy">
          <Spinner className="h-6 w-6" label="Verifying email address" />
          <p className="text-sm text-on-surface-variant">Verifying your email address…</p>
        </div>
      </AuthCard>
    );
  }

  if (status === "success") {
    return (
      <AuthCard
        eyebrow="Email Verification"
        title="Your account is ready."
        description="Your email address has been confirmed. Sign in to continue."
      >
        <div className="space-y-5">
          <Alert variant="success" title="Email verified">
            Email verified — your account is now active.
          </Alert>
          <Link
            href="/auth/login"
            className={buttonClasses({ variant: "primary", size: "lg", fullWidth: true })}
          >
            Sign In
          </Link>
        </div>
      </AuthCard>
    );
  }

  const validEmail = EMAIL_PATTERN.test(email.trim());

  return (
    <AuthCard
      eyebrow="Email Verification"
      title="Check your inbox."
      description="Use either the 6-digit code or the verification link to activate your account."
      footer={backFooter}
    >
      <div className="space-y-5">
        {status === "invalid" ? (
          <Alert variant="error" title="Verification unavailable">
            {errorMessage}
          </Alert>
        ) : (
          <ul className="space-y-1.5 rounded-xl border border-outline/80 bg-surface-container-low px-4 py-3 text-xs leading-relaxed text-on-surface-variant">
            <li>
              <strong className="font-semibold text-midnight-charcoal">Option 1:</strong>{" "}
              Enter the 6-digit code below (expires in 10 minutes).
            </li>
            <li>
              <strong className="font-semibold text-midnight-charcoal">Option 2:</strong>{" "}
              Open the verification link from the same message (expires in 24 hours).
            </li>
          </ul>
        )}

        {validEmail && resendMessage ? (
          <Alert variant="info" title="Verification requested">
            <div className="space-y-1">
              <p>
                Address entered:{" "}
                <span className="font-mono font-medium text-midnight-charcoal">
                  {maskEmailForDisplay(email)}
                </span>
              </p>
              <p>{resendMessage}</p>
            </div>
          </Alert>
        ) : null}

        <form onSubmit={handleVerifyOtp} noValidate className="space-y-4 pt-1">
          <Input
            label="Email address"
            name="email"
            type="email"
            autoComplete="email"
            placeholder="name@example.com"
            leftIcon={<Mail className="h-4 w-4" />}
            value={email}
            error={emailError}
            hint="Enter the email address you registered with. Editing this field does not change your account email."
            onBlur={() => setEmailError(validateEmailField())}
            onChange={(event) => {
              setEmail(event.target.value);
              if (emailError) setEmailError(undefined);
            }}
          />

          <OtpInput
            label="6-digit verification code"
            value={otpCode}
            onChange={(next) => {
              setOtpCode(next);
              if (otpError) setOtpError(undefined);
            }}
            error={otpError}
            disabled={verifyingOtp}
            hint="Enter the 6 digits from your verification message."
          />

          <Button type="submit" variant="primary" size="lg" fullWidth loading={verifyingOtp}>
            {verifyingOtp ? "Verifying code…" : "Verify Code"}
          </Button>

          <ResendCountdown
            secondsRemaining={cooldownSeconds}
            loading={resending}
            fullWidth
            label="Resend code and verification link"
            onResend={handleResend}
          />
        </form>

        <p className="text-center text-xs leading-relaxed text-on-surface-variant">
          Can&apos;t find it? Check your spam or junk folder, or wait until the countdown ends
          to resend. In local development with the console sink enabled, codes and links
          appear in the backend API terminal rather than an email inbox.
        </p>
      </div>
    </AuthCard>
  );
}
