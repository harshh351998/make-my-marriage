import { useId, type InputHTMLAttributes, type ReactNode } from "react";

export interface InputProps extends InputHTMLAttributes<HTMLInputElement> {
  label: string;
  hint?: string;
  error?: string;
  leftIcon?: ReactNode;
  rightSlot?: ReactNode;
}

export function Input({
  label,
  hint,
  error,
  leftIcon,
  rightSlot,
  id,
  className = "",
  ...rest
}: InputProps) {
  const generatedId = useId();
  const inputId = id ?? generatedId;
  const hintId = hint ? `${inputId}-hint` : undefined;
  const errorId = error ? `${inputId}-error` : undefined;
  const describedBy = [hintId, errorId].filter(Boolean).join(" ") || undefined;

  return (
    <div className="w-full space-y-1.5">
      <label
        htmlFor={inputId}
        className="block text-[13px] font-semibold tracking-[0.015em] text-midnight-charcoal"
      >
        {label}
      </label>
      <div className="relative flex items-center">
        {leftIcon ? (
          <span
            aria-hidden="true"
            className="pointer-events-none absolute left-3.5 text-on-surface-variant"
          >
            {leftIcon}
          </span>
        ) : null}
        <input
          id={inputId}
          aria-invalid={error ? true : undefined}
          aria-describedby={describedBy}
          className={[
            "h-11 w-full rounded-lg border bg-surface-container-lowest text-sm text-midnight-charcoal placeholder:text-on-surface-variant/60",
            "transition-[border-color,box-shadow] duration-[180ms] ease-out",
            "focus:border-deep-burgundy focus:outline-none focus:ring-2 focus:ring-deep-burgundy/15",
            "disabled:cursor-not-allowed disabled:bg-surface-container-low disabled:opacity-65",
            error
              ? "border-error focus:border-error focus:ring-error/20"
              : "border-outline hover:border-outline-variant",
            leftIcon ? "pl-10" : "pl-3.5",
            rightSlot ? "pr-11" : "pr-3.5",
            className,
          ]
            .filter(Boolean)
            .join(" ")}
          {...rest}
        />
        {rightSlot ? <div className="absolute right-2 flex items-center">{rightSlot}</div> : null}
      </div>
      {hint && !error ? (
        <p id={hintId} className="text-xs leading-relaxed text-on-surface-variant">
          {hint}
        </p>
      ) : null}
      {error ? (
        <p id={errorId} role="alert" className="text-xs font-medium text-error">
          {error}
        </p>
      ) : null}
    </div>
  );
}
