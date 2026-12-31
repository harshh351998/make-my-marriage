"use client";

import { AlertCircle, CheckCircle2, Info, X } from "lucide-react";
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

export type ToastVariant = "success" | "info" | "error";

export interface ToastOptions {
  variant?: ToastVariant;
  title?: string;
  message: string;
  durationMs?: number;
}

interface ToastItem {
  id: string;
  variant: ToastVariant;
  title?: string;
  message: string;
  durationMs: number;
}

interface ToastContextValue {
  showToast: (options: ToastOptions) => void;
  dismissToast: (id: string) => void;
}

const DEFAULT_DURATION_MS = 5000;
const MAX_VISIBLE_TOASTS = 3;

const ToastContext = createContext<ToastContextValue | null>(null);

const NOOP_TOAST_VALUE: ToastContextValue = {
  showToast: () => undefined,
  dismissToast: () => undefined,
};

const VARIANT_CLASSES: Record<ToastVariant, string> = {
  success: "border-antique-gold/60 bg-surface-container-lowest text-midnight-charcoal",
  info: "border-outline bg-surface-container-lowest text-midnight-charcoal",
  error: "border-deep-burgundy/55 bg-surface-container-lowest text-deep-burgundy",
};

function ToastIcon({ variant }: { variant: ToastVariant }) {
  if (variant === "success") {
    return <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-antique-gold" aria-hidden="true" />;
  }
  if (variant === "error") {
    return <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-deep-burgundy" aria-hidden="true" />;
  }
  return <Info className="mt-0.5 h-4 w-4 shrink-0 text-on-surface-variant" aria-hidden="true" />;
}

function ToastCard({
  item,
  onDismiss,
}: {
  item: ToastItem;
  onDismiss: (id: string) => void;
}) {
  const [paused, setPaused] = useState(false);

  useEffect(() => {
    if (paused || item.durationMs <= 0) {
      return;
    }
    const timer = window.setTimeout(() => {
      onDismiss(item.id);
    }, item.durationMs);
    return () => window.clearTimeout(timer);
  }, [item.id, item.durationMs, onDismiss, paused]);

  const role = item.variant === "error" ? "alert" : "status";
  const ariaLive = item.variant === "error" ? "assertive" : "polite";

  return (
    <div
      role={role}
      aria-live={ariaLive}
      onMouseEnter={() => setPaused(true)}
      onMouseLeave={() => setPaused(false)}
      onFocus={() => setPaused(true)}
      onBlur={() => setPaused(false)}
      className={`pointer-events-auto flex w-full max-w-sm items-start gap-3 rounded-xl border px-4 py-3 shadow-sm motion-safe:transition-opacity ${VARIANT_CLASSES[item.variant]}`}
    >
      <ToastIcon variant={item.variant} />
      <div className="min-w-0 flex-1 space-y-0.5">
        {item.title ? (
          <p className="text-xs font-semibold tracking-wide text-midnight-charcoal">
            {item.title}
          </p>
        ) : null}
        <p className="text-sm leading-snug text-on-surface-variant">{item.message}</p>
      </div>
      <button
        type="button"
        onClick={() => onDismiss(item.id)}
        aria-label="Dismiss notification"
        className="shrink-0 rounded-md p-1 text-on-surface-variant hover:bg-surface-container-low hover:text-midnight-charcoal focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-deep-burgundy"
      >
        <X className="h-3.5 w-3.5" aria-hidden="true" />
      </button>
    </div>
  );
}

export function ToastProvider({ children }: { children: ReactNode }) {
  const [toasts, setToasts] = useState<ToastItem[]>([]);
  const counterRef = useRef(0);

  const dismissToast = useCallback((id: string) => {
    setToasts((prev) => prev.filter((item) => item.id !== id));
  }, []);

  const showToast = useCallback((options: ToastOptions) => {
    counterRef.current += 1;
    const id = `toast-${counterRef.current}`;
    const next: ToastItem = {
      id,
      variant: options.variant ?? "info",
      title: options.title,
      message: options.message,
      durationMs: options.durationMs ?? DEFAULT_DURATION_MS,
    };
    setToasts((prev) => [...prev.slice(-(MAX_VISIBLE_TOASTS - 1)), next]);
  }, []);

  const value = useMemo(
    () => ({ showToast, dismissToast }),
    [showToast, dismissToast],
  );

  return (
    <ToastContext.Provider value={value}>
      {children}
      <div
        aria-label="Notifications"
        className="pointer-events-none fixed inset-x-4 top-20 z-50 flex flex-col items-center gap-2 sm:inset-x-auto sm:right-6 sm:top-20 sm:items-end"
      >
        {toasts.map((item) => (
          <ToastCard key={item.id} item={item} onDismiss={dismissToast} />
        ))}
      </div>
    </ToastContext.Provider>
  );
}

export function useToast(): ToastContextValue {
  return useContext(ToastContext) ?? NOOP_TOAST_VALUE;
}
