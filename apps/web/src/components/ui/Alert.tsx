import { AlertCircle, CheckCircle2, Info, TriangleAlert } from "lucide-react";
import type { ReactNode } from "react";

export type AlertVariant = "info" | "success" | "warning" | "error";

const ALERT_STYLES: Record<
  AlertVariant,
  { container: string; iconColor: string; role: "status" | "alert" }
> = {
  info: {
    container: "bg-surface-container-low border-antique-gold/55 text-midnight-charcoal",
    iconColor: "text-antique-gold",
    role: "status",
  },
  success: {
    container: "bg-success-container border-success/35 text-on-success-container",
    iconColor: "text-success",
    role: "status",
  },
  warning: {
    container: "bg-secondary-container border-secondary/70 text-on-secondary-container",
    iconColor: "text-deep-burgundy",
    role: "status",
  },
  error: {
    container: "bg-error-container border-error/40 text-on-error-container",
    iconColor: "text-error",
    role: "alert",
  },
};

function AlertIcon({ variant, className }: { variant: AlertVariant; className: string }) {
  switch (variant) {
    case "success":
      return <CheckCircle2 className={className} aria-hidden="true" />;
    case "warning":
      return <TriangleAlert className={className} aria-hidden="true" />;
    case "error":
      return <AlertCircle className={className} aria-hidden="true" />;
    default:
      return <Info className={className} aria-hidden="true" />;
  }
}

export interface AlertProps {
  variant?: AlertVariant;
  title?: string;
  children: ReactNode;
  className?: string;
}

export function Alert({
  variant = "info",
  title,
  children,
  className = "",
}: AlertProps) {
  const style = ALERT_STYLES[variant];
  return (
    <div
      role={style.role}
      className={`flex items-start gap-3 rounded-lg border px-4 py-3 text-sm leading-relaxed ${style.container} ${className}`}
    >
      <AlertIcon variant={variant} className={`mt-0.5 h-4 w-4 shrink-0 ${style.iconColor}`} />
      <div className="min-w-0 flex-1 space-y-0.5">
        {title ? <p className="font-semibold tracking-[0.005em]">{title}</p> : null}
        <div className="text-[13.5px] opacity-95">{children}</div>
      </div>
    </div>
  );
}
