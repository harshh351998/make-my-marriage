import { Spinner } from "@/components/ui/Spinner";

export default function Loading() {
  return (
    <div className="flex min-h-[60vh] items-center justify-center bg-surface px-5">
      <div className="flex flex-col items-center gap-3 text-deep-burgundy">
        <Spinner className="h-6 w-6" label="Loading Make My Marriage" />
        <p className="font-mono text-[11px] uppercase tracking-[0.14em] text-on-surface-variant">
          Preparing workspace…
        </p>
      </div>
    </div>
  );
}
