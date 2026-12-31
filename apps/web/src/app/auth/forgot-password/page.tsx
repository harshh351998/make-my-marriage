import Link from "next/link";
import { AuthCard } from "@/components/auth/AuthCard";
import { ForgotPasswordForm } from "@/components/auth/ForgotPasswordForm";
import { AppShell } from "@/components/layout/AppShell";

export default function ForgotPasswordPage() {
  return (
    <AppShell>
      <AuthCard
        eyebrow="Account Recovery"
        title="Reset your passphrase."
        description="Enter your verified email address and we will send a single-use recovery link if the account is eligible."
        footer={
          <span>
            Remembered your passphrase?{" "}
            <Link
              href="/auth/login"
              className="text-deep-burgundy underline underline-offset-4 hover:text-deep-burgundy-hover"
            >
              Back to sign in
            </Link>
          </span>
        }
      >
        <ForgotPasswordForm />
      </AuthCard>
    </AppShell>
  );
}
