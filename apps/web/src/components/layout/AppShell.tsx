"use client";

import { Menu, X } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { useAuth } from "@/components/auth/AuthProvider";
import { apiFetch } from "@/lib/api-client";

const NAV_ITEMS = [
  { href: "/#experience", label: "Experience" },
  { href: "/#principles", label: "Principles" },
  { href: "/#foundation", label: "Design System" },
] as const;

export function AppShell({ children }: { children: ReactNode }) {
  const router = useRouter();
  const { status, clearLocalAuth } = useAuth();
  const [menuOpen, setMenuOpen] = useState(false);
  const [signingOut, setSigningOut] = useState(false);
  const toggleRef = useRef<HTMLButtonElement>(null);

  async function handleSignOut() {
    setSigningOut(true);
    try {
      await apiFetch<{ logged_out: boolean }>("/auth/logout", { method: "POST" });
    } catch {
      // Clear local auth mirror even if session already expired.
    } finally {
      clearLocalAuth();
      setSigningOut(false);
      setMenuOpen(false);
      router.replace("/auth/login?reason=signed_out");
    }
  }

  useEffect(() => {
    if (!menuOpen) {
      return;
    }
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        setMenuOpen(false);
        toggleRef.current?.focus();
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [menuOpen]);

  return (
    <div className="flex min-h-screen flex-col bg-surface text-on-surface">
      <a
        href="#main-content"
        className="sr-only focus:not-sr-only focus:fixed focus:left-4 focus:top-4 focus:z-50 focus:rounded-md focus:bg-deep-burgundy focus:px-4 focus:py-2 focus:text-sm focus:text-champagne-ivory"
      >
        Skip to content
      </a>

      <header className="sticky top-0 z-30 border-b border-outline/80 bg-surface/92 backdrop-blur-sm">
        <div className="mx-auto flex h-[76px] w-full max-w-[1280px] items-center justify-between px-5 md:px-8 lg:px-12">
          <Link
            href="/"
            className="flex shrink-0 items-center gap-3 whitespace-nowrap font-serif text-[22px] font-semibold tracking-[-0.01em] text-midnight-charcoal md:text-[25px]"
          >
            <span
              aria-hidden="true"
              className="inline-block h-2 w-2 rounded-full bg-antique-gold"
            />
            <span>Make My Marriage</span>
          </Link>

          <nav aria-label="Main navigation" className="hidden items-center gap-8 lg:flex">
            {NAV_ITEMS.map((item) => (
              <Link
                key={item.href}
                href={item.href}
                className="whitespace-nowrap text-xs font-semibold uppercase tracking-[0.14em] text-on-surface-variant transition-colors hover:text-deep-burgundy"
              >
                {item.label}
              </Link>
            ))}
            {status === "authenticated" ? (
              <>
                <Link
                  href="/settings/sessions"
                  className="whitespace-nowrap text-xs font-semibold uppercase tracking-[0.14em] text-on-surface-variant transition-colors hover:text-deep-burgundy"
                >
                  Sessions
                </Link>
                <button
                  type="button"
                  onClick={() => void handleSignOut()}
                  disabled={signingOut}
                  className="shrink-0 cursor-pointer whitespace-nowrap rounded-full border border-antique-gold/65 bg-surface-container-low px-3.5 py-1.5 font-mono text-[11px] uppercase tracking-[0.1em] text-deep-burgundy transition-colors hover:border-deep-burgundy hover:bg-primary-container/50 disabled:opacity-60"
                >
                  {signingOut ? "Signing out..." : "Sign Out"}
                </button>
              </>
            ) : (
              <>
                <Link
                  href="/auth/login"
                  className="whitespace-nowrap text-xs font-semibold uppercase tracking-[0.14em] text-on-surface-variant transition-colors hover:text-deep-burgundy"
                >
                  Sign In
                </Link>
                <Link
                  href="/auth/register"
                  className="shrink-0 whitespace-nowrap rounded-full border border-antique-gold/65 bg-surface-container-low px-3.5 py-1.5 font-mono text-[11px] uppercase tracking-[0.1em] text-deep-burgundy transition-colors hover:border-deep-burgundy hover:bg-primary-container/50"
                >
                  Create Account
                </Link>
              </>
            )}
          </nav>

          <button
            ref={toggleRef}
            type="button"
            onClick={() => setMenuOpen((prev) => !prev)}
            aria-label={menuOpen ? "Close navigation menu" : "Open navigation menu"}
            aria-expanded={menuOpen}
            aria-controls="mobile-navigation"
            className="inline-flex h-10 w-10 cursor-pointer items-center justify-center rounded-lg border border-outline bg-surface-container-low text-midnight-charcoal transition-colors hover:border-antique-gold lg:hidden"
          >
            {menuOpen ? (
              <X className="h-5 w-5" aria-hidden="true" />
            ) : (
              <Menu className="h-5 w-5" aria-hidden="true" />
            )}
          </button>
        </div>

        <nav
          id="mobile-navigation"
          aria-label="Mobile navigation"
          hidden={!menuOpen}
          className="border-t border-outline/80 bg-surface-container-low px-5 py-4 lg:hidden"
        >
          <div className="flex flex-col gap-3">
            {NAV_ITEMS.map((item) => (
              <Link
                key={item.href}
                href={item.href}
                onClick={() => setMenuOpen(false)}
                className="py-1.5 text-xs font-semibold uppercase tracking-[0.14em] text-midnight-charcoal transition-colors hover:text-deep-burgundy"
              >
                {item.label}
              </Link>
            ))}
            <div className="flex flex-wrap items-center gap-3 border-t border-outline/60 pt-3">
              {status === "authenticated" ? (
                <>
                  <Link
                    href="/settings/sessions"
                    onClick={() => setMenuOpen(false)}
                    className="py-1.5 text-xs font-semibold uppercase tracking-[0.14em] text-midnight-charcoal transition-colors hover:text-deep-burgundy"
                  >
                    Sessions
                  </Link>
                  <button
                    type="button"
                    onClick={() => void handleSignOut()}
                    disabled={signingOut}
                    className="inline-block cursor-pointer rounded-full border border-antique-gold/65 bg-surface-container-lowest px-3.5 py-1.5 font-mono text-[11px] uppercase tracking-[0.08em] text-deep-burgundy disabled:opacity-60"
                  >
                    {signingOut ? "Signing out..." : "Sign Out"}
                  </button>
                </>
              ) : (
                <>
                  <Link
                    href="/auth/login"
                    onClick={() => setMenuOpen(false)}
                    className="py-1.5 text-xs font-semibold uppercase tracking-[0.14em] text-midnight-charcoal transition-colors hover:text-deep-burgundy"
                  >
                    Sign In
                  </Link>
                  <Link
                    href="/auth/register"
                    onClick={() => setMenuOpen(false)}
                    className="inline-block rounded-full border border-antique-gold/65 bg-surface-container-lowest px-3.5 py-1.5 font-mono text-[11px] uppercase tracking-[0.08em] text-deep-burgundy"
                  >
                    Create Account
                  </Link>
                </>
              )}
            </div>
          </div>
        </nav>
      </header>

      <main id="main-content" className="flex-1">
        {children}
      </main>

      <footer className="border-t border-outline/80 bg-surface-container-low/60">
        <div className="mx-auto flex w-full max-w-[1280px] flex-col gap-3 px-5 py-8 text-[11px] uppercase tracking-[0.14em] text-on-surface-variant md:flex-row md:items-center md:justify-between md:px-8 lg:px-12">
          <span className="font-semibold text-midnight-charcoal">Make My Marriage</span>
          <span>One journey. Two families. A lifetime of memories.</span>
        </div>
      </footer>
    </div>
  );
}
