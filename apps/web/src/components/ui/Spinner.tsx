export function Spinner({
  className = "h-4 w-4",
  label = "Loading",
}: {
  className?: string;
  label?: string;
}) {
  return (
    <span
      role="status"
      aria-label={label}
      className={`inline-block rounded-full border-2 border-current border-r-transparent animate-spin motion-reduce:animate-none ${className}`}
    />
  );
}
