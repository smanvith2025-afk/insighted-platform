export function PaginationControls({
  page,
  totalPages,
  total,
  onPageChange,
}: {
  page: number;
  totalPages: number;
  total: number;
  onPageChange: (nextPage: number) => void;
}) {
  return (
    <div className="mt-6 flex flex-wrap items-center justify-between gap-3 border-t border-[#232b3b] pt-4 text-xs text-[#98a4b8]">
      <span>
        Page <strong className="text-[#e6ecf5]">{page}</strong> of{" "}
        <strong className="text-[#e6ecf5]">{totalPages}</strong> · {total} total result
        {total === 1 ? "" : "s"}
      </span>
      <div className="flex items-center gap-2">
        <button
          type="button"
          disabled={page <= 1}
          onClick={() => onPageChange(page - 1)}
          className="rounded-md border border-[#232b3b] bg-[#121721] px-3 py-1.5 text-xs text-[#e6ecf5] disabled:cursor-not-allowed disabled:opacity-40"
        >
          Previous
        </button>
        <button
          type="button"
          disabled={page >= totalPages}
          onClick={() => onPageChange(page + 1)}
          className="rounded-md border border-[#232b3b] bg-[#121721] px-3 py-1.5 text-xs text-[#e6ecf5] disabled:cursor-not-allowed disabled:opacity-40"
        >
          Next
        </button>
      </div>
    </div>
  );
}
