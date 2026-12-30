import { Button } from "@/components/ui/button";

/**
 * Pagination footer for paged tables: Previous / page x of y / Next.
 * Extracted from SkillManagement so every big list shares one look.
 *
 * Props
 *  - page, pageCount: current 1-based page and total pages
 *  - onPage: (nextPage) => void
 *  - className: extra wrapper classes
 */
export default function Pagination({ page, pageCount, onPage, className = "" }) {
  const current = Math.min(page, pageCount);
  return (
    <div
      className={`flex items-center justify-between border-t px-6 py-3 ${className}`}
    >
      <Button
        type="button"
        variant="outline"
        size="sm"
        disabled={current <= 1}
        onClick={() => onPage(current - 1)}
      >
        Previous
      </Button>
      <span className="text-sm font-medium text-muted-foreground">
        Page {current} of {pageCount}
      </span>
      <Button
        type="button"
        variant="outline"
        size="sm"
        disabled={current >= pageCount}
        onClick={() => onPage(current + 1)}
      >
        Next
      </Button>
    </div>
  );
}
