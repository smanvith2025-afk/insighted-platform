export function DemoDataBanner({
  compact = false,
  label = "Sample / Demo Curriculum — Unverified Archetype Data",
}: {
  compact?: boolean;
  label?: string;
}) {
  if (compact) {
    return (
      <span className="inline-flex items-center rounded-full border border-amber-500/40 bg-amber-500/10 px-2 py-0.5 font-mono text-[10px] font-medium text-amber-300">
        Demo / Unverified
      </span>
    );
  }
  return (
    <div
      role="note"
      className="rounded-lg border border-amber-500/40 bg-amber-500/10 px-4 py-2.5 text-xs text-amber-200"
    >
      <strong className="font-semibold text-amber-300">{label}.</strong> These entries illustrate
      configurable Indian engineering college structures (autonomous, state university, and
      national institute archetypes) and are <strong>not</strong> official verified university
      syllabi.
    </div>
  );
}
