"use client";

import Link from "next/link";
import { AppShell } from "@/components/layout/AppShell";
import { Alert, Button, buttonClasses, Card, CardContent, CardHeader, CardTitle } from "@/components/ui";

export default function GlobalError({
  reset,
}: {
  error: Error & { digest?: string };
  reset: () => void;
}) {
  return (
    <AppShell>
      <div className="mx-auto flex w-full max-w-[600px] px-5 py-20 md:py-28">
        <Card variant="elevated" className="w-full">
          <CardHeader>
            <p className="font-mono text-[11px] uppercase tracking-[0.16em] text-antique-gold">
              Unexpected Error
            </p>
            <CardTitle className="mt-2">Something interrupted this page.</CardTitle>
          </CardHeader>
          <CardContent className="space-y-5">
            <Alert variant="error">
              We could not complete your view safely. No sensitive details were exposed.
            </Alert>
            <div className="flex flex-wrap gap-3">
              <Button variant="primary" onClick={() => reset()}>
                Try Again
              </Button>
              <Link href="/" className={buttonClasses({ variant: "secondary" })}>
                Return Home
              </Link>
            </div>
          </CardContent>
        </Card>
      </div>
    </AppShell>
  );
}
