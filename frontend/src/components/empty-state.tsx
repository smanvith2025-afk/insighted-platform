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
    <div className="rounded-xl border border-[#232b3b] bg-[#121721] p-10 text-center">
      <h2 className="text-sm font-semibold text-[#e6ecf5]">{title}</h2>
      <p className="mx-auto mt-2 max-w-md text-xs text-[#98a4b8]">{description}</p>
      {actionLabel && actionHref && (
        <Link
          href={actionHref}
          className="mt-4 inline-block rounded-lg bg-[#38bdf8] px-4 py-2 text-xs font-semibold text-[#0b0e14]"
        >
          {actionLabel}
        </Link>
      )}
    </div>
  );
}
