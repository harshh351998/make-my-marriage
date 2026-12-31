import type { ButtonHTMLAttributes, ReactNode } from "react";
import { Spinner } from "./Spinner";

export type ButtonVariant = "primary" | "secondary" | "ghost" | "danger";
export type ButtonSize = "sm" | "md" | "lg";

const VARIANT_CLASSES: Record<ButtonVariant, string> = {
  primary:
    "bg-deep-burgundy text-champagne-ivory hover:bg-deep-burgundy-hover active:bg-deep-burgundy-active border border-transparent shadow-[0_6px_18px_-8px_rgba(84,28,43,0.45)]",
  secondary:
    "bg-surface-container-lowest text-midnight-charcoal border border-outline hover:bg-surface-container-low hover:border-antique-gold/60",
  ghost:
    "bg-transparent text-midnight-charcoal border border-transparent hover:bg-surface-container/70",
  danger:
    "bg-error text-on-error border border-transparent hover:bg-error-hover",
};

const SIZE_CLASSES: Record<ButtonSize, string> = {
  sm: "h-9 px-3.5 text-xs tracking-[0.02em] rounded-md gap-1.5",
  md: "h-11 px-5 text-sm tracking-[0.015em] rounded-lg gap-2",
  lg: "h-12 px-6 text-sm tracking-[0.02em] rounded-lg gap-2.5",
};

export interface ButtonStyleOptions {
  variant?: ButtonVariant;
  size?: ButtonSize;
  fullWidth?: boolean;
  className?: string;
}

/** Shared button styling for `<button>`, `<a>`, and Next.js `<Link>` (no nested interactive elements). */
export function buttonClasses({
  variant = "primary",
  size = "md",
  fullWidth = false,
  className = "",
}: ButtonStyleOptions = {}): string {
  return [
    "inline-flex items-center justify-center font-medium transition-[background-color,border-color,color,transform] duration-[180ms] ease-out",
    "disabled:cursor-not-allowed disabled:opacity-55",
    "cursor-pointer select-none whitespace-nowrap",
    VARIANT_CLASSES[variant],
    SIZE_CLASSES[size],
    fullWidth ? "w-full" : "",
    className,
  ]
    .filter(Boolean)
    .join(" ");
}

export interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: ButtonVariant;
  size?: ButtonSize;
  loading?: boolean;
  fullWidth?: boolean;
  children: ReactNode;
}

export function Button({
  variant = "primary",
  size = "md",
  loading = false,
  fullWidth = false,
  disabled,
  className = "",
  type = "button",
  children,
  ...rest
}: ButtonProps) {
  const isDisabled = disabled || loading;

  return (
    <button
      type={type}
      disabled={isDisabled}
      aria-busy={loading || undefined}
      className={buttonClasses({ variant, size, fullWidth, className })}
      {...rest}
    >
      {loading ? <Spinner className="h-4 w-4" label="Working" /> : null}
      <span>{children}</span>
    </button>
  );
}
