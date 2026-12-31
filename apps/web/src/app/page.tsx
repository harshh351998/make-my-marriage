import { ArrowRight, CalendarDays, ShieldCheck, Users } from "lucide-react";
import Link from "next/link";
import { AppShell } from "@/components/layout/AppShell";
import {
  Alert,
  buttonClasses,
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui";
import { ArchConceptCard } from "@/components/welcome/ArchConceptCard";
import { PrimitivePreviewForm } from "@/components/welcome/PrimitivePreviewForm";

const PILLARS = [
  {
    index: "01",
    title: "Two Families, Clear Boundaries",
    description:
      "Dedicated spaces for Bride and Groom families with private guest lists, separate approvals, and shared celebration planning.",
    icon: Users,
  },
  {
    index: "02",
    title: "Thoughtful Multi-Event Flow",
    description:
      "Mehendi, Haldi, Sangeet, and the ceremony — organised with distinct internal coordination and guest-facing itineraries.",
    icon: CalendarDays,
  },
  {
    index: "03",
    title: "Security-First Foundation",
    description:
      "Built on least-privilege PostgreSQL roles, cookie-only sessions, strict CSRF checks, and zero raw tokens stored in the database.",
    icon: ShieldCheck,
  },
] as const;

export default function HomePage() {
  return (
    <AppShell>
      <div className="mx-auto w-full max-w-[1280px] px-5 md:px-8 lg:px-12">
        {/* Hero — static Server Component content paired with small CSS-3D client frame */}
        <section
          id="experience"
          className="grid grid-cols-1 items-center gap-12 py-16 md:py-24 lg:grid-cols-12 lg:gap-16 lg:py-28"
        >
          <div className="lg:col-span-7">
            <p className="font-mono text-[11px] uppercase tracking-[0.18em] text-antique-gold">
              One journey · Two families
            </p>

            <h1 className="mt-5 font-serif text-[40px] font-medium leading-[1.06] tracking-[-0.02em] text-midnight-charcoal sm:text-[52px] lg:text-[64px]">
              A considered workspace for{" "}
              <em className="font-medium italic text-deep-burgundy">every ceremony.</em>
            </h1>

            <p className="mt-6 max-w-[520px] text-base leading-[1.7] text-on-surface-variant md:text-[18px]">
              Make My Marriage brings couples, both families, and wedding timelines into
              one calm editorial workspace — designed for how Indian weddings are actually
              planned together.
            </p>

            <div className="mt-8 flex flex-col gap-3 sm:flex-row sm:items-center">
              <Link
                href="/auth/register"
                className={buttonClasses({
                  variant: "primary",
                  size: "lg",
                  className: "w-full sm:w-auto",
                })}
              >
                <span>Create Account</span>
                <ArrowRight className="h-4 w-4" aria-hidden="true" />
              </Link>
              <Link
                href="/auth/login"
                className={buttonClasses({
                  variant: "secondary",
                  size: "lg",
                  className: "w-full sm:w-auto",
                })}
              >
                Sign In
              </Link>
            </div>

            <div className="mt-10 h-px w-16 bg-antique-gold" />
            <p className="mt-4 font-mono text-[11px] uppercase tracking-[0.14em] text-on-surface-variant">
              Editorial wedding workspace · Security-first architecture
            </p>
          </div>

          <ArchConceptCard />
        </section>

        {/* Core Pillars — pure Server Component markup */}
        <section id="principles" className="border-t border-outline/80 py-16 md:py-20">
          <div className="max-w-[600px]">
            <p className="font-mono text-[11px] uppercase tracking-[0.16em] text-antique-gold">
              Architecture &amp; Craft
            </p>
            <h2 className="mt-3 font-serif text-[32px] font-medium leading-[1.15] text-midnight-charcoal md:text-[38px]">
              Built thoughtfully, one verified milestone at a time.
            </h2>
          </div>

          <div className="mt-10 grid grid-cols-1 gap-6 md:grid-cols-3">
            {PILLARS.map((pillar) => {
              const Icon = pillar.icon;
              return (
                <Card key={pillar.index} variant="outlined" className="p-6">
                  <div className="flex items-center justify-between">
                    <span className="font-mono text-[11px] tracking-[0.12em] text-antique-gold">
                      {pillar.index}
                    </span>
                    <Icon className="h-5 w-5 text-deep-burgundy" aria-hidden="true" />
                  </div>
                  <h3 className="mt-5 font-serif text-[23px] font-semibold leading-[1.25] text-midnight-charcoal">
                    {pillar.title}
                  </h3>
                  <p className="mt-2.5 text-sm leading-relaxed text-on-surface-variant">
                    {pillar.description}
                  </p>
                </Card>
              );
            })}
          </div>
        </section>

        {/* Shared Interface Primitives Showcase */}
        <section id="foundation" className="border-t border-outline/80 py-16 md:py-20">
          <div className="grid grid-cols-1 gap-10 lg:grid-cols-12">
            <div className="space-y-4 lg:col-span-5">
              <p className="font-mono text-[11px] uppercase tracking-[0.16em] text-antique-gold">
                Shared Interface Primitives
              </p>
              <h2 className="font-serif text-[30px] font-medium leading-[1.15] text-midnight-charcoal md:text-[36px]">
                Tokens, accessible forms &amp; live validation.
              </h2>
              <p className="text-sm leading-relaxed text-on-surface-variant">
                This interactive preview demonstrates the reusable form components,
                keyboard focus styles, reduced-motion defaults, and editorial palette
                tokens that power account access and upcoming planning workflows.
              </p>

              <div className="space-y-2.5 pt-2">
                <Alert variant="info" title="Same-origin proxy ready">
                  Browser requests stay on <code>/api/v1/*</code> with streaming byte
                  limits, timeouts, and multi-cookie forwarding.
                </Alert>
                <Alert variant="success" title="Reduced motion respected">
                  Animations flatten automatically when{" "}
                  <code>prefers-reduced-motion: reduce</code> is active.
                </Alert>
                <Alert variant="error" title="Error state styling">
                  Accessible contrast and <code>role=&quot;alert&quot;</code> semantics
                  for validation and security feedback.
                </Alert>
              </div>
            </div>

            <div className="lg:col-span-7">
              <Card variant="elevated">
                <CardHeader>
                  <CardTitle>Interactive Component Preview</CardTitle>
                  <CardDescription>
                    Try submitting empty or invalid values to inspect inline validation.
                    Demo form only — no data leaves your browser. Use Create Account or
                    Sign In above for real access.
                  </CardDescription>
                </CardHeader>
                <CardContent>
                  <PrimitivePreviewForm />
                </CardContent>
              </Card>
            </div>
          </div>
        </section>
      </div>
    </AppShell>
  );
}
