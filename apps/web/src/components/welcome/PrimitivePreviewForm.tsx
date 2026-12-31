"use client";

import { Mail } from "lucide-react";
import Link from "next/link";
import { useState, type FormEvent } from "react";
import { Alert, Button, buttonClasses, Input, PasswordInput } from "@/components/ui";

const EMAIL_PATTERN = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;
const MIN_PASSWORD_LENGTH = 12;
const MAX_PASSWORD_LENGTH = 128;

interface FieldErrors {
  email?: string;
  password?: string;
}

function validatePreviewInputs(email: string, password: string): FieldErrors {
  const errors: FieldErrors = {};
  const trimmedEmail = email.trim();

  if (!trimmedEmail) {
    errors.email = "Enter an email address to test validation.";
  } else if (!EMAIL_PATTERN.test(trimmedEmail) || trimmedEmail.length > 320) {
    errors.email = "Enter a valid email address (for example, name@example.com).";
  }

  if (!password) {
    errors.password = "Enter a passphrase to test validation.";
  } else if (!password.trim()) {
    errors.password = "Passphrase cannot contain only whitespace.";
  } else if (password.length < MIN_PASSWORD_LENGTH) {
    errors.password = `Passphrase must be at least ${MIN_PASSWORD_LENGTH} characters.`;
  } else if (password.length > MAX_PASSWORD_LENGTH) {
    errors.password = `Passphrase must be at most ${MAX_PASSWORD_LENGTH} characters.`;
  }

  return errors;
}

export function PrimitivePreviewForm() {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [errors, setErrors] = useState<FieldErrors>({});
  const [validated, setValidated] = useState(false);

  function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const nextErrors = validatePreviewInputs(email, password);
    setErrors(nextErrors);
    setValidated(Object.keys(nextErrors).length === 0);
  }

  function handleReset() {
    setEmail("");
    setPassword("");
    setErrors({});
    setValidated(false);
  }

  return (
    <form onSubmit={handleSubmit} noValidate className="space-y-4">
      <Input
        label="Email address (demo)"
        type="email"
        autoComplete="off"
        placeholder="name@example.com"
        leftIcon={<Mail className="h-4 w-4" />}
        value={email}
        error={errors.email}
        onChange={(event) => {
          setEmail(event.target.value);
          setValidated(false);
          if (errors.email) {
            setErrors((prev) => ({ ...prev, email: undefined }));
          }
        }}
        hint="Client-side validation preview only — no account is checked or created."
      />

      <PasswordInput
        label="Passphrase (demo)"
        autoComplete="off"
        placeholder="12 to 128 characters"
        value={password}
        error={errors.password}
        onChange={(event) => {
          setPassword(event.target.value);
          setValidated(false);
          if (errors.password) {
            setErrors((prev) => ({ ...prev, password: undefined }));
          }
        }}
        hint="Preview mirrors the approved 12–128 character policy. Toggle visibility with the eye button."
      />

      <div className="flex flex-wrap items-center gap-3 pt-1">
        <Button type="submit" variant="primary">
          Test Validation
        </Button>
        <Button type="button" variant="secondary" onClick={handleReset}>
          Clear
        </Button>
        <Link href="/auth/login" className={buttonClasses({ variant: "ghost" })}>
          Sign In
        </Link>
      </div>

      {validated ? (
        <Alert variant="info" title="Client-side format check passed">
          Inputs satisfy the client-side preview rules. No request was sent to any server.
        </Alert>
      ) : null}
    </form>
  );
}
