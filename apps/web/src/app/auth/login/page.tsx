import Link from "next/link";
import { Suspense } from "react";
import { AuthCard } from "@/components/auth/AuthCard";
import { LoginForm } from "@/components/auth/LoginForm";
import { AppShell } from "@/components/layout/AppShell";
import { Spinner } from "@/components/ui";

export default function LoginPage() {
  return (
    <AppShell>
      <AuthCard
        eyebrow="Account Access"
        title="Sign in to your account."
        description="Continue coordinating your celebration across both families in one private workspace."
        footer={
          <span>
            New to Make My Marriage?{" "}
            <Link
              href="/auth/register"
              className="text-deep-burgundy underline underline-offset-4 hover:text-deep-burgundy-hover"
            >
              Create account
            </Link>
          </span>
        }
      >
        <Suspense
          fallback={
            <div className="flex items-center justify-center gap-3 py-6 text-sm text-on-surface-variant">
              <Spinner className="h-4 w-4" />
              <span>Loading sign-in form...</span>
            </div>
          }
        >
          <LoginForm />
        </Suspense>
      </AuthCard>
    </AppShell>
  );
}
