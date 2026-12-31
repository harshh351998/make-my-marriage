import type { HTMLAttributes, ReactNode } from "react";

export type CardVariant = "elevated" | "outlined" | "tonal" | "arch";

const CARD_VARIANTS: Record<CardVariant, string> = {
  elevated:
    "bg-surface-container-lowest border border-outline/80 rounded-xl shadow-[var(--shadow-editorial)]",
  outlined:
    "bg-surface-container-low border border-outline rounded-xl",
  tonal:
    "bg-surface-container/75 border border-outline/60 rounded-xl",
  arch:
    "bg-surface-container-lowest border border-outline/90 mmm-arch-card shadow-[var(--shadow-editorial)]",
};

export interface CardProps extends HTMLAttributes<HTMLDivElement> {
  variant?: CardVariant;
  children: ReactNode;
}

export function Card({
  variant = "elevated",
  className = "",
  children,
  ...rest
}: CardProps) {
  return (
    <div
      className={[CARD_VARIANTS[variant], className].filter(Boolean).join(" ")}
      {...rest}
    >
      {children}
    </div>
  );
}

export function CardHeader({
  className = "",
  children,
}: {
  className?: string;
  children: ReactNode;
}) {
  return <div className={`p-6 pb-4 ${className}`}>{children}</div>;
}

export function CardTitle({
  className = "",
  children,
}: {
  className?: string;
  children: ReactNode;
}) {
  return (
    <h3 className={`font-serif text-[26px] font-medium leading-[1.2] tracking-[-0.01em] text-midnight-charcoal ${className}`}>
      {children}
    </h3>
  );
}

export function CardDescription({
  className = "",
  children,
}: {
  className?: string;
  children: ReactNode;
}) {
  return (
    <p className={`mt-1.5 text-sm leading-relaxed text-on-surface-variant ${className}`}>
      {children}
    </p>
  );
}

export function CardContent({
  className = "",
  children,
}: {
  className?: string;
  children: ReactNode;
}) {
  return <div className={`px-6 pb-6 ${className}`}>{children}</div>;
}
