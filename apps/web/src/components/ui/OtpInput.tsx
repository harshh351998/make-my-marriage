"use client";

import { useId, useRef, type ClipboardEvent, type KeyboardEvent } from "react";

export interface OtpInputProps {
  value: string;
  onChange: (nextValue: string) => void;
  length?: number;
  label?: string;
  hint?: string;
  error?: string;
  disabled?: boolean;
  onComplete?: (code: string) => void;
}

export function OtpInput({
  value,
  onChange,
  length = 6,
  label = "Verification code",
  hint,
  error,
  disabled = false,
  onComplete,
}: OtpInputProps) {
  const groupId = useId();
  const errorId = `${groupId}-error`;
  const hintId = `${groupId}-hint`;
  const inputsRef = useRef<Array<HTMLInputElement | null>>([]);

  const digits = Array.from({ length }, (_, index) => value[index] ?? "");
  const describedBy =
    [hint ? hintId : null, error ? errorId : null].filter(Boolean).join(" ") || undefined;

  function focusIndex(index: number) {
    const clamped = Math.max(0, Math.min(length - 1, index));
    inputsRef.current[clamped]?.focus();
    inputsRef.current[clamped]?.select();
  }

  function updateDigits(nextDigits: string[], nextFocusIndex?: number) {
    const sanitized = nextDigits
      .map((char) => (/\d/.test(char) ? char : ""))
      .slice(0, length);
    const joined = sanitized.join("");
    onChange(joined);
    if (typeof nextFocusIndex === "number") {
      focusIndex(nextFocusIndex);
    }
    if (joined.length === length && onComplete) {
      onComplete(joined);
    }
  }

  function handleDigitChange(index: number, raw: string) {
    const numeric = raw.replace(/\D/g, "");
    if (!numeric) {
      const next = [...digits];
      next[index] = "";
      updateDigits(next);
      return;
    }

    const next = [...digits];
    if (numeric.length === 1) {
      next[index] = numeric;
      updateDigits(next, index < length - 1 ? index + 1 : undefined);
      return;
    }

    // Handle multi-digit mobile autofill or keyboard paste into a single box.
    for (let offset = 0; offset < numeric.length && index + offset < length; offset += 1) {
      next[index + offset] = numeric[offset];
    }
    const target = Math.min(length - 1, index + numeric.length);
    updateDigits(next, target);
  }

  function handleKeyDown(index: number, event: KeyboardEvent<HTMLInputElement>) {
    if (event.key === "Backspace") {
      if (digits[index]) {
        const next = [...digits];
        next[index] = "";
        updateDigits(next);
      } else if (index > 0) {
        const next = [...digits];
        next[index - 1] = "";
        updateDigits(next, index - 1);
      }
      event.preventDefault();
      return;
    }
    if (event.key === "ArrowLeft" && index > 0) {
      event.preventDefault();
      focusIndex(index - 1);
      return;
    }
    if (event.key === "ArrowRight" && index < length - 1) {
      event.preventDefault();
      focusIndex(index + 1);
    }
  }

  function handlePaste(event: ClipboardEvent<HTMLInputElement>) {
    event.preventDefault();
    const pasted = event.clipboardData.getData("text").replace(/\D/g, "").slice(0, length);
    if (!pasted) {
      return;
    }
    const next = Array.from({ length }, (_, idx) => pasted[idx] ?? "");
    updateDigits(next, Math.min(length - 1, pasted.length - 1));
  }

  return (
    <div className="space-y-1.5" role="group" aria-labelledby={`${groupId}-label`}>
      <label
        id={`${groupId}-label`}
        htmlFor={`${groupId}-digit-0`}
        className="block text-sm font-medium text-midnight-charcoal"
      >
        {label}
      </label>

      <div className="flex items-center gap-2 sm:gap-2.5">
        {digits.map((digit, index) => (
          <input
            key={`${groupId}-${index}`}
            ref={(el) => {
              inputsRef.current[index] = el;
            }}
            id={`${groupId}-digit-${index}`}
            name={index === 0 ? "otp_code" : undefined}
            type="text"
            inputMode="numeric"
            pattern="\d*"
            maxLength={length}
            autoComplete={index === 0 ? "one-time-code" : "off"}
            aria-label={`Digit ${index + 1} of ${length}`}
            aria-invalid={Boolean(error)}
            aria-describedby={describedBy}
            disabled={disabled}
            value={digit}
            onChange={(event) => handleDigitChange(index, event.target.value)}
            onKeyDown={(event) => handleKeyDown(index, event)}
            onPaste={handlePaste}
            onFocus={(event) => event.target.select()}
            className={`h-12 min-w-0 flex-1 rounded-xl border bg-surface-container-lowest text-center font-mono text-xl font-semibold text-midnight-charcoal transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-deep-burgundy disabled:cursor-not-allowed disabled:opacity-60 ${
              error
                ? "border-deep-burgundy"
                : "border-outline hover:border-antique-gold focus-visible:border-deep-burgundy"
            }`}
          />
        ))}
      </div>

      {hint && !error ? (
        <p id={hintId} className="text-xs text-on-surface-variant">
          {hint}
        </p>
      ) : null}
      {error ? (
        <p id={errorId} role="alert" className="text-xs text-deep-burgundy">
          {error}
        </p>
      ) : null}
    </div>
  );
}
