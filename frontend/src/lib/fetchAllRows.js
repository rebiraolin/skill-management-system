/* Paged read of a whole table/collection.

   Supabase/PostgREST silently caps a single response (max_rows), so a plain
   `.select().order()` returns at most that many rows with no indication that
   anything was dropped - the admin user table, the role catalogue and the
   workspace's role/requirements joins all read as "complete" lists. This
   helper pages with `.range()` until the server says it has everything, and
   fails loudly instead of returning a short list.

   Mirrors the backend's `supabase_store.fetch_all_rows`.

   `buildQuery` is a factory (not a builder): each page needs a fresh query,
   and filters/orders declared in the factory are re-applied automatically.
   Ask for a total with `.select(cols, { count: "exact" })` inside the
   factory; without it the loop falls back to "page came back short" and can
   stop early if the server truncates below `pageSize`.

   Returns the same `{ data, error }` shape as a plain Supabase call so call
   sites keep their existing error handling. */

const DEFAULT_PAGE_SIZE = 500;
const DEFAULT_MAX_ROWS = 50_000;

export async function fetchAllRows(buildQuery, options = {}) {
  const { pageSize = DEFAULT_PAGE_SIZE, maxRows = DEFAULT_MAX_ROWS } = options;
  const rows = [];
  let total = null;
  let from = 0;

  try {
    for (;;) {
      const result = await buildQuery().range(from, from + pageSize - 1);
      if (result.error) return { data: null, error: result.error };
      const page = result.data || [];
      if (from === 0) total = result.count ?? null;
      rows.push(...page);
      if (page.length === 0) break;
      // Advance by what we actually received: if the server truncated the
      // window (max_rows < pageSize) starting at from+pageSize would skip
      // the rows in between.
      from += page.length;
      if (total != null ? rows.length >= total : page.length < pageSize) break;
      if (rows.length >= maxRows) {
        return {
          data: null,
          error: new Error(
            `Query exceeded ${maxRows} rows; refusing to return a truncated list.`,
          ),
        };
      }
    }
    return { data: rows, error: null, count: total };
  } catch (error) {
    return { data: null, error };
  }
}

export default fetchAllRows;
