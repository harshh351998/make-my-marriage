"use client";

import { RefreshCw } from "lucide-react";
import { useEffect, useState } from "react";
import { Button, type ButtonVariant } from "@/components/ui";

export interface ResendCountdownProps {
  secondsRemaining: number;
  loading?: boolean;
  disabled?: boolean;
  label?: string;
  cooldownNote?: string;
  variant?: ButtonVariant;
  fullWidth?: boolean;
  onResend: () => void | Promise<void>;
  onComplete?: () => void;
}

function formatCountdown(totalSeconds: number): string {
  const safe = Math.max(0, totalSeconds);
  const mins = Math.floor(safe / 60);
  const secs = safe % 60;
  return `${String(mins).padStart(2, "0")}:${String(secs).padStart(2, "0")}`;
}

export function ResendCountdown({
  secondsRemaining,
  loading = false,
  disabled = false,
  label = "Resend code and verification link",
  cooldownNote = "For security, you can request a new code and link once every 60 seconds.",
  variant = "secondary",
  fullWidth = false,
  onResend,
  onComplete,
}: ResendCountdownProps) {
  const [announcedReady, setAnnouncedReady] = useState(false);

  useEffect(() => {
    if (secondsRemaining === 0) {
      const timer = window.setTimeout(() => {
        setAnnouncedReady(true);
        onComplete?.();
      }, 0);
      return () => window.clearTimeout(timer);
    }
    const timer = window.setTimeout(() => setAnnouncedReady(false), 0);
    return () => window.clearTimeout(timer);
  }, [secondsRemaining, onComplete]);

  const isCountingDown = secondsRemaining > 0;

  return (
    <div className={fullWidth ? "w-full space-y-1.5" : "inline-block space-y-1.5"}>
      <Button
        type="button"
        variant={variant}
        fullWidth={fullWidth}
        loading={loading}
        disabled={disabled || isCountingDown}
        onClick={() => void onResend()}
      >
        <span className="inline-flex items-center gap-2">
          <RefreshCw className="h-4 w-4 shrink-0" aria-hidden="true" />
          <span>
            {isCountingDown ? `${label} (${formatCountdown(secondsRemaining)})` : label}
          </span>
        </span>
      </Button>
      {isCountingDown && cooldownNote ? (
        <p className="text-center text-xs text-on-surface-variant">{cooldownNote}</p>
      ) : null}
      <span className="sr-only" aria-live="polite">
        {announcedReady ? "You can now request a new code and verification link." : ""}
      </span>
    </div>
  );
}
