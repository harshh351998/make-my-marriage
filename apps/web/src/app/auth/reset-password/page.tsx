import Link from "next/link";
import { AuthCard } from "@/components/auth/AuthCard";
import { ResetPasswordClient } from "@/components/auth/ResetPasswordClient";
import { AppShell } from "@/components/layout/AppShell";

export default function ResetPasswordPage() {
  return (
    <AppShell>
      <AuthCard
        eyebrow="Account Recovery"
        title="Choose a new passphrase."
        description="Updating your passphrase closes all existing browser sessions immediately."
        footer={
          <span>
            Need a new link?{" "}
            <Link
              href="/auth/forgot-password"
              className="text-deep-burgundy underline underline-offset-4 hover:text-deep-burgundy-hover"
            >
              Account recovery
            </Link>
          </span>
        }
      >
        <ResetPasswordClient />
      </AuthCard>
    </AppShell>
  );
}
