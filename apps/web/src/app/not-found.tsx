import Link from "next/link";
import { AppShell } from "@/components/layout/AppShell";
import { buttonClasses, Card, CardContent, CardHeader, CardTitle } from "@/components/ui";

export default function NotFoundPage() {
  return (
    <AppShell>
      <div className="mx-auto flex w-full max-w-[600px] px-5 py-20 md:py-28">
        <Card variant="outlined" className="w-full p-2">
          <CardHeader>
            <p className="font-mono text-[11px] uppercase tracking-[0.16em] text-antique-gold">
              404 · Page Not Found
            </p>
            <CardTitle className="mt-2">This page is not part of the workspace yet.</CardTitle>
          </CardHeader>
          <CardContent className="space-y-5">
            <p className="text-sm leading-relaxed text-on-surface-variant">
              The address you entered does not match an available page. If you followed a
              link, return to the home page to continue exploring Make My Marriage.
            </p>
            <Link href="/" className={buttonClasses({ variant: "primary" })}>
              Return Home
            </Link>
          </CardContent>
        </Card>
      </div>
    </AppShell>
  );
}
