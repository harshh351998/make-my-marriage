import type { ReactNode } from "react";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui";

export interface AuthCardProps {
  eyebrow: string;
  title: string;
  description: string;
  children: ReactNode;
  footer?: ReactNode;
}

export function AuthCard({
  eyebrow,
  title,
  description,
  children,
  footer,
}: AuthCardProps) {
  return (
    <div className="mx-auto flex w-full max-w-[480px] px-5 py-12 md:py-20">
      <Card variant="elevated" className="w-full overflow-hidden">
        <div aria-hidden="true" className="h-1 w-full bg-deep-burgundy" />
        <CardHeader className="pt-8">
          <p className="font-mono text-[11px] uppercase tracking-[0.18em] text-antique-gold">
            {eyebrow}
          </p>
          <CardTitle className="mt-2.5 text-[30px] leading-[1.15]">{title}</CardTitle>
          <CardDescription>{description}</CardDescription>
        </CardHeader>
        <CardContent className="space-y-5 pb-8">
          {children}
          {footer ? (
            <div className="border-t border-outline/70 pt-4 text-xs leading-relaxed text-on-surface-variant">
              {footer}
            </div>
          ) : null}
        </CardContent>
      </Card>
    </div>
  );
}
