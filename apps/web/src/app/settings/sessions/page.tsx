import { SessionsClient } from "@/components/auth/SessionsClient";
import { AppShell } from "@/components/layout/AppShell";

export default function SessionsSettingsPage() {
  return (
    <AppShell>
      <div className="mx-auto w-full max-w-[880px] px-5 py-12 md:px-8 md:py-16">
        <SessionsClient />
      </div>
    </AppShell>
  );
}
