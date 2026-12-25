import Link from "next/link";

export function EmptyState({
  title,
  description,
  actionLabel,
  actionHref,
}: {
  title: string;
  description: string;
  actionLabel?: string;
  actionHref?: string;
}) {
  return (
    <div className="ie-surface rounded-xl px-6 py-12 text-center">
      <h2 className="text-sm font-medium tracking-tight text-[var(--text-primary)]">{title}</h2>
      <p className="mx-auto mt-2 max-w-md text-xs leading-relaxed text-[var(--text-secondary)]">
        {description}
      </p>
      {actionLabel && actionHref && (
        <Link
          href={actionHref}
          className="ie-btn-primary mt-5 inline-flex items-center rounded-lg px-4 py-2 text-xs"
        >
          {actionLabel}
        </Link>
      )}
    </div>
  );
}
