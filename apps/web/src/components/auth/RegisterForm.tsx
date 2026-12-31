"use client";

import { Mail, User } from "lucide-react";
import Link from "next/link";
import { useEffect, useState, type FormEvent } from "react";
import { AuthCard } from "@/components/auth/AuthCard";
import { maskEmailForDisplay } from "@/components/auth/mask-email";
import { ResendCountdown } from "@/components/auth/ResendCountdown";
import {
  Alert,
  Button,
  buttonClasses,
  Input,
  OtpInput,
  PasswordInput,
  useToast,
} from "@/components/ui";
import { ApiClientError, apiFetch } from "@/lib/api-client";

const EMAIL_PATTERN = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;
const OTP_PATTERN = /^\d{6}$/;
const MIN_PASSWORD_LENGTH = 12;
const MAX_PASSWORD_LENGTH = 128;
const RESEND_COOLDOWN_SECONDS = 60;

interface FieldErrors {
  display_name?: string;
  email?: string;
  password?: string;
  confirm_password?: string;
}

interface GenericAcceptedData {
  message: string;
}

interface VerifyResponseData {
  account_status: string;
  email_verified: boolean;
}

function validateDisplayName(displayName: string): string | undefined {
  const trimmed = displayName.trim();
  if (!trimmed) {
    return "Enter your full name or preferred display name.";
  }
  if (trimmed.length > 150) {
    return "Display name must be at most 150 characters.";
  }
  return undefined;
}

function validateEmail(email: string): string | undefined {
  const trimmed = email.trim();
  if (!trimmed) {
    return "Enter your email address.";
  }
  if (trimmed.length > 320 || !EMAIL_PATTERN.test(trimmed)) {
    return "Enter a valid email address.";
  }
  return undefined;
}

function validatePassword(password: string): string | undefined {
  if (!password) {
    return "Create a passphrase for your account.";
  }
  if (!password.trim()) {
    return "Passphrase cannot contain only whitespace.";
  }
  if (password.length < MIN_PASSWORD_LENGTH) {
    return `Passphrase must be at least ${MIN_PASSWORD_LENGTH} characters.`;
  }
  if (password.length > MAX_PASSWORD_LENGTH) {
    return `Passphrase must be at most ${MAX_PASSWORD_LENGTH} characters.`;
  }
  return undefined;
}

function validateConfirmPassword(password: string, confirmPassword: string): string | undefined {
  if (!confirmPassword) {
    return "Confirm your passphrase.";
  }
  if (confirmPassword !== password) {
    return "Passphrases do not match.";
  }
  return undefined;
}

function validateRegister(
  displayName: string,
  email: string,
  password: string,
  confirmPassword: string,
): FieldErrors {
  const errors: FieldErrors = {};
  const nameErr = validateDisplayName(displayName);
  const emailErr = validateEmail(email);
  const passErr = validatePassword(password);
  const confirmErr = validateConfirmPassword(password, confirmPassword);
  if (nameErr) errors.display_name = nameErr;
  if (emailErr) errors.email = emailErr;
  if (passErr) errors.password = passErr;
  if (confirmErr) errors.confirm_password = confirmErr;
  return errors;
}

export function RegisterForm() {
  const { showToast } = useToast();

  const [displayName, setDisplayName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [errors, setErrors] = useState<FieldErrors>({});
  const [formError, setFormError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  const [pendingMessage, setPendingMessage] = useState<string | null>(null);
  const [verifiedSuccess, setVerifiedSuccess] = useState(false);
  const [otpCode, setOtpCode] = useState("");
  const [otpError, setOtpError] = useState<string | undefined>(undefined);
  const [verifyingOtp, setVerifyingOtp] = useState(false);
  const [otpFormError, setOtpFormError] = useState<string | null>(null);

  const [cooldownSeconds, setCooldownSeconds] = useState(0);
  const [resending, setResending] = useState(false);
  const [resendFeedback, setResendFeedback] = useState<{
    variant: "info" | "error";
    text: string;
  } | null>(null);

  useEffect(() => {
    if (cooldownSeconds <= 0) {
      return;
    }
    const timer = window.setInterval(() => {
      setCooldownSeconds((prev) => (prev > 1 ? prev - 1 : 0));
    }, 1000);
    return () => window.clearInterval(timer);
  }, [cooldownSeconds]);

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setFormError(null);
    setResendFeedback(null);

    const nextErrors = validateRegister(displayName, email, password, confirmPassword);
    setErrors(nextErrors);
    if (Object.keys(nextErrors).length > 0) {
      return;
    }

    setSubmitting(true);
    try {
      const response = await apiFetch<GenericAcceptedData>("/auth/register", {
        method: "POST",
        json: {
          display_name: displayName.trim(),
          email: email.trim(),
          password,
          confirm_password: confirmPassword,
        },
      });
      setPassword("");
      setConfirmPassword("");
      setPendingMessage(response.data.message);
      setCooldownSeconds(RESEND_COOLDOWN_SECONDS);
    } catch (err) {
      if (err instanceof ApiClientError) {
        if (err.details.length > 0) {
          const mapped: FieldErrors = {};
          for (const detail of err.details) {
            if (detail.field === "display_name") mapped.display_name = detail.message;
            if (detail.field === "email") mapped.email = detail.message;
            if (detail.field === "password") mapped.password = detail.message;
          }
          setErrors(mapped);
        }
        setFormError(err.message);
      } else {
        setFormError("We could not reach the service right now. Please try again.");
      }
    } finally {
      setSubmitting(false);
    }
  }

  async function handleVerifyOtp(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setOtpFormError(null);
    if (!OTP_PATTERN.test(otpCode)) {
      setOtpError("Enter the 6-digit verification code from your email.");
      return;
    }
    setOtpError(undefined);
    setVerifyingOtp(true);
    try {
      const res = await apiFetch<VerifyResponseData>("/auth/email/verify-otp", {
        method: "POST",
        json: { email: email.trim(), otp_code: otpCode },
      });
      if (res.data.email_verified && res.data.account_status === "ACTIVE") {
        setOtpCode("");
        setVerifiedSuccess(true);
        showToast({
          variant: "success",
          title: "Email verified",
          message: "Your email has been verified.",
        });
      } else {
        setOtpCode("");
        setOtpFormError(
          "This verification code or link is invalid, expired, or has already been used. Request a new code and verification link to continue.",
        );
      }
    } catch (err) {
      setOtpCode("");
      if (err instanceof ApiClientError) {
        if (err.status === 429) {
          setOtpFormError("Too many attempts. Please wait before trying again.");
        } else if (err.status === 400) {
          setOtpFormError(
            "This verification code or link is invalid, expired, or has already been used. Request a new code and verification link to continue.",
          );
        } else if (err.status === 0 || err.status >= 500) {
          setOtpFormError(
            "We could not reach the service right now. Check your connection and try again.",
          );
        } else {
          setOtpFormError(err.message);
        }
      } else {
        setOtpFormError(
          "We could not reach the service right now. Check your connection and try again.",
        );
      }
    } finally {
      setVerifyingOtp(false);
    }
  }

  async function handleResend() {
    const emailErr = validateEmail(email);
    if (emailErr) {
      setResendFeedback({ variant: "error", text: "Enter a valid email address first." });
      return;
    }

    setResending(true);
    setResendFeedback(null);
    setOtpFormError(null);
    try {
      const response = await apiFetch<GenericAcceptedData>("/auth/email/resend", {
        method: "POST",
        json: { email: email.trim() },
      });
      setOtpCode("");
      setCooldownSeconds(RESEND_COOLDOWN_SECONDS);
      setResendFeedback({ variant: "info", text: response.data.message });
      showToast({
        variant: "info",
        message: "If the account is eligible, a new verification code and link have been requested.",
      });
    } catch (err) {
      const message =
        err instanceof ApiClientError
          ? err.status === 429
            ? "Too many resend requests. Please wait before trying again."
            : err.status === 0 || err.status >= 500
              ? "We could not reach the service right now. Check your connection and try again."
              : err.message
          : "We could not reach the service right now. Check your connection and try again.";
      setResendFeedback({ variant: "error", text: message });
    } finally {
      setResending(false);
    }
  }

  const registrationFooter = (
    <span>
      Already registered?{" "}
      <Link
        href="/auth/login"
        className="text-deep-burgundy underline underline-offset-4 hover:text-deep-burgundy-hover"
      >
        Sign in
      </Link>{" "}
      ·{" "}
      <Link
        href="/auth/verify-email"
        className="text-deep-burgundy underline underline-offset-4 hover:text-deep-burgundy-hover"
      >
        Resend verification
      </Link>
    </span>
  );

  if (verifiedSuccess) {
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

  if (pendingMessage) {
    const maskedEmail = maskEmailForDisplay(email);
    return (
      <AuthCard
        eyebrow="Email Verification"
        title="Check your inbox."
        description="Use either the 6-digit code or the verification link to activate your account."
        footer={registrationFooter}
      >
        <div className="space-y-5">
          <Alert variant="info" title="Verification requested">
            <div className="space-y-1.5">
              <p>
                Address entered:{" "}
                <span className="font-mono font-medium text-midnight-charcoal">
                  {maskedEmail}
                </span>
              </p>
              <p>{pendingMessage}</p>
            </div>
          </Alert>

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

          <form onSubmit={handleVerifyOtp} noValidate className="space-y-4">
            {otpFormError ? (
              <Alert variant="error" title="Could not verify code">
                {otpFormError}
              </Alert>
            ) : null}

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
          </form>

          {resendFeedback ? (
            <Alert variant={resendFeedback.variant}>{resendFeedback.text}</Alert>
          ) : null}

          <div className="space-y-3 pt-1">
            <ResendCountdown
              secondsRemaining={cooldownSeconds}
              loading={resending}
              fullWidth
              label="Resend code and verification link"
              onResend={handleResend}
            />
            <Button
              type="button"
              variant="ghost"
              fullWidth
              onClick={() => {
                setPendingMessage(null);
                setResendFeedback(null);
                setOtpCode("");
                setOtpError(undefined);
                setOtpFormError(null);
                setCooldownSeconds(0);
              }}
            >
              Use a different email
            </Button>
            <p className="text-center text-xs leading-relaxed text-on-surface-variant">
              Can&apos;t find it? Check your spam or junk folder, or wait until the countdown
              ends to resend. In local development with the console sink enabled, codes and
              links appear in the backend API terminal rather than an email inbox.
            </p>
          </div>
        </div>
      </AuthCard>
    );
  }

  return (
    <AuthCard
      eyebrow="Account Setup"
      title="Create your account."
      description="Start with a verified email address. Workspaces and weddings follow once your account is active."
      footer={registrationFooter}
    >
      <form onSubmit={handleSubmit} noValidate className="space-y-4">
        {formError ? <Alert variant="error">{formError}</Alert> : null}

        <Input
          label="Full name"
          name="display_name"
          type="text"
          autoComplete="name"
          placeholder="e.g. Aarav Mehta"
          leftIcon={<User className="h-4 w-4" />}
          value={displayName}
          error={errors.display_name}
          onBlur={() =>
            setErrors((prev) => ({
              ...prev,
              display_name: validateDisplayName(displayName),
            }))
          }
          onChange={(event) => {
            setDisplayName(event.target.value);
            if (errors.display_name) {
              setErrors((prev) => ({ ...prev, display_name: undefined }));
            }
          }}
        />

        <Input
          label="Email address"
          name="email"
          type="email"
          autoComplete="email"
          placeholder="name@example.com"
          leftIcon={<Mail className="h-4 w-4" />}
          value={email}
          error={errors.email}
          onBlur={() =>
            setErrors((prev) => ({
              ...prev,
              email: validateEmail(email),
            }))
          }
          onChange={(event) => {
            setEmail(event.target.value);
            if (errors.email) {
              setErrors((prev) => ({ ...prev, email: undefined }));
            }
          }}
        />

        <PasswordInput
          label="Passphrase"
          name="password"
          autoComplete="new-password"
          placeholder="12 to 128 characters"
          value={password}
          error={errors.password}
          onBlur={() =>
            setErrors((prev) => ({
              ...prev,
              password: validatePassword(password),
              confirm_password:
                confirmPassword.length > 0
                  ? validateConfirmPassword(password, confirmPassword)
                  : prev.confirm_password,
            }))
          }
          onChange={(event) => {
            const nextPassword = event.target.value;
            setPassword(nextPassword);
            if (errors.password || errors.confirm_password) {
              setErrors((prev) => ({
                ...prev,
                password: undefined,
                confirm_password:
                  confirmPassword.length > 0 && prev.confirm_password
                    ? validateConfirmPassword(nextPassword, confirmPassword)
                    : prev.confirm_password,
              }));
            }
          }}
          hint="Passphrases with spaces or Unicode characters are welcome."
        />

        <PasswordInput
          label="Confirm passphrase"
          name="confirm_password"
          autoComplete="new-password"
          placeholder="Re-enter your passphrase"
          value={confirmPassword}
          error={errors.confirm_password}
          onBlur={() =>
            setErrors((prev) => ({
              ...prev,
              confirm_password: validateConfirmPassword(password, confirmPassword),
            }))
          }
          onChange={(event) => {
            setConfirmPassword(event.target.value);
            if (errors.confirm_password) {
              setErrors((prev) => ({ ...prev, confirm_password: undefined }));
            }
          }}
        />

        <Button type="submit" variant="primary" size="lg" fullWidth loading={submitting}>
          Create Account
        </Button>
      </form>
    </AuthCard>
  );
}
