import { Suspense } from "react";
import { AuthCard } from "@/components/auth/AuthCard";
import { VerifyEmailClient } from "@/components/auth/VerifyEmailClient";
import { AppShell } from "@/components/layout/AppShell";
import { Spinner } from "@/components/ui";

export default function VerifyEmailPage() {
  return (
    <AppShell>
      <Suspense
        fallback={
          <AuthCard
            eyebrow="Email Verification"
            title="Check your inbox."
            description="Loading verification view."
          >
            <div className="flex flex-col items-center gap-3 py-6 text-deep-burgundy">
              <Spinner className="h-6 w-6" label="Loading verification view" />
            </div>
          </AuthCard>
        }
      >
        <VerifyEmailClient />
      </Suspense>
    </AppShell>
  );
}
