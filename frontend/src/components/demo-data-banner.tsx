export function DemoDataBanner({
  compact = false,
  label = "Sample / Demo Curriculum — Unverified Archetype Data",
}: {
  compact?: boolean;
  label?: string;
}) {
  if (compact) {
    return (
      <span
        style={{
          backgroundColor: "var(--warn-bg)",
          borderColor: "var(--warn-border)",
          color: "var(--warn-text)",
        }}
        className="inline-flex items-center rounded-md border px-2 py-0.5 font-mono text-[10px] font-medium"
      >
        Demo / Unverified
      </span>
    );
  }
  return (
    <div
      role="note"
      style={{
        backgroundColor: "var(--warn-bg)",
        borderColor: "var(--warn-border)",
        color: "var(--warn-text)",
      }}
      className="rounded-xl border px-4 py-3 text-xs leading-relaxed"
    >
      <strong className="font-semibold">{label}.</strong> These entries illustrate configurable
      Indian engineering college structures (autonomous, state university, and national institute
      archetypes) and are <strong>not</strong> official verified university syllabi.
    </div>
  );
}
