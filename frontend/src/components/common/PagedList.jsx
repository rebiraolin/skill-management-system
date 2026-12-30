import { useMemo, useState } from "react";
import { ChevronDown } from "lucide-react";
import { Button } from "@/components/ui/button";
import SearchInput from "./SearchInput";

/**
 * Reusable paged list with optional client-side search.
 * Extracted from LndDashboard (was locally defined) so Admin + L&D
 * share one implementation and one SearchInput.
 *
 * Props
 *  - items: array
 *  - renderItem: (item, index) => node
 *  - renderSlice: (shown: array) => node  // alternative: custom slice renderer (e.g. table)
 *  - empty: node shown when items is empty
 *  - searchKeys: (item) => string , if provided, a SearchInput appears
 *  - searchPlaceholder: string
 *  - initial, step: pagination numbers
 */
export default function PagedList({
  items,
  renderItem,
  renderSlice,
  initial = 10,
  step = 10,
  empty,
  searchKeys,
  searchPlaceholder = "Search...",
  initialQuery = "",
}) {
  const [visible, setVisible] = useState(initial);
  const [lastItems, setLastItems] = useState(items);
  const [query, setQuery] = useState(initialQuery);

  if (items !== lastItems) {
    setLastItems(items);
    setVisible(initial);
  }

  const trimmed = query.trim().toLowerCase();
  const filtered = useMemo(() => {
    if (!searchKeys || !trimmed) return items;
    return items.filter((item) =>
      searchKeys(item).toLowerCase().includes(trimmed),
    );
  }, [items, trimmed, searchKeys]);

  if (!items.length) return empty || null;

  const shown = filtered.slice(0, visible);
  const remaining = filtered.length - shown.length;

  return (
    <>
      {searchKeys && (
        <div className="col-span-full mb-2.5">
          <SearchInput
            value={query}
            onChange={(v) => {
              setQuery(v);
              setVisible(initial);
            }}
            placeholder={searchPlaceholder}
            ariaLabel="Search list"
            wrapperClassName="max-w-[280px]"
          />
        </div>
      )}
      {!filtered.length && (
        <div className="col-span-full rounded-md bg-muted px-3 py-2.5 text-sm text-muted-foreground">
          No matches for “{query.trim()}”.
        </div>
      )}
      {renderSlice ? renderSlice(shown) : shown.map(renderItem)}
      {remaining > 0 && (
        <Button
          type="button"
          variant="outline"
          className="col-span-full mt-2 w-full border-dashed text-muted-foreground"
          onClick={() => setVisible((v) => v + step)}
        >
          <ChevronDown size={12} /> See more ({remaining} more)
        </Button>
      )}
    </>
  );
}
