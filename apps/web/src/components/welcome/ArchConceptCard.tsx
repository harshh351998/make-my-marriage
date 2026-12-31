"use client";

import { motion } from "motion/react";
import { Card } from "@/components/ui/Card";

const ARCH_EASE = [0.22, 1, 0.36, 1] as const;

export function ArchConceptCard() {
  return (
    <motion.div
      initial={{ opacity: 0, y: 24, rotateX: 4 }}
      animate={{ opacity: 1, y: 0, rotateX: 0 }}
      transition={{ duration: 0.85, delay: 0.08, ease: ARCH_EASE }}
      className="mmm-perspective lg:col-span-5"
    >
      <motion.div
        whileHover={{ rotateY: -2.5, rotateX: 1.5, y: -4 }}
        transition={{ duration: 0.35, ease: ARCH_EASE }}
        className="mx-auto max-w-[400px]"
      >
        <Card variant="arch" className="relative overflow-hidden px-8 pb-10 pt-20 text-center">
          <div
            aria-hidden="true"
            className="pointer-events-none absolute inset-x-6 top-6 bottom-6 rounded-t-full border border-antique-gold/35"
          />
          <div className="relative space-y-5">
            <p className="font-mono text-[11px] uppercase tracking-[0.2em] text-antique-gold">
              Illustrative Concept
            </p>
            <div className="mx-auto h-px w-10 bg-outline" />
            <p className="font-serif text-[32px] font-medium leading-[1.15] text-deep-burgundy">
              Aarav &amp; Priya
            </p>
            <p className="text-xs uppercase tracking-[0.16em] text-on-surface-variant">
              Udaipur · November
            </p>
            <div className="mx-auto mt-6 grid max-w-[260px] grid-cols-2 gap-3 text-left">
              <div className="rounded-lg border border-outline/80 bg-surface-container-low p-3">
                <p className="font-mono text-[10px] uppercase tracking-[0.12em] text-on-surface-variant">
                  Families
                </p>
                <p className="mt-1 font-serif text-xl font-semibold text-midnight-charcoal">
                  Bride &amp; Groom
                </p>
              </div>
              <div className="rounded-lg border border-outline/80 bg-surface-container-low p-3">
                <p className="font-mono text-[10px] uppercase tracking-[0.12em] text-on-surface-variant">
                  Access
                </p>
                <p className="mt-1 font-serif text-xl font-semibold text-success">
                  Scoped
                </p>
              </div>
            </div>
            <p className="pt-2 text-[11px] leading-relaxed text-on-surface-variant">
              Visual preview only. Create an account above; collaborative workspaces
              follow next.
            </p>
          </div>
        </Card>
      </motion.div>
    </motion.div>
  );
}
