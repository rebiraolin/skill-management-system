import test from 'node:test';
import assert from 'node:assert/strict';
import fetchAllRows from './fetchAllRows.js';

/* Fake Supabase builder: `.range(from, to)` resolves like the real builder
   (awaitable) and can simulate PostgREST's max_rows truncation. */
function builderFor(pages, { count = null, error = null, capRows = null } = {}) {
  const calls = [];
  const build = () => ({
    range(from, to) {
      calls.push([from, to]);
      if (error) return Promise.resolve({ data: null, error, count });
      const wanted = to - from + 1;
      const window = capRows == null ? wanted : Math.min(wanted, capRows);
      // Pages are pre-sliced from one flat list by absolute index.
      const flat = pages.flat();
      return Promise.resolve({
        data: flat.slice(from, from + window),
        error: null,
        count,
      });
    },
  });
  build.calls = calls;
  return build;
}

test('returns a single page untouched when everything fits', async () => {
  const build = builderFor([[{ id: 1 }, { id: 2 }]], { count: 2 });
  const { data, error, count } = await fetchAllRows(build);
  assert.equal(error, null);
  assert.deepEqual(data, [{ id: 1 }, { id: 2 }]);
  assert.equal(count, 2);
  assert.equal(build.calls.length, 1);
});

test('pages until the reported total is reached', async () => {
  const flat = Array.from({ length: 7 }, (_, i) => ({ id: i }));
  const build = builderFor([flat.slice(0, 3), flat.slice(3, 6), flat.slice(6)], {
    count: 7,
  });
  const { data, error } = await fetchAllRows(build, { pageSize: 3 });
  assert.equal(error, null);
  assert.deepEqual(
    data.map((row) => row.id),
    [0, 1, 2, 3, 4, 5, 6],
  );
  assert.deepEqual(
    build.calls,
    [
      [0, 2],
      [3, 5],
      [6, 8],
    ],
    'windows must advance contiguously',
  );
});

test('server-side row cap never skips rows in the gap', async () => {
  const flat = Array.from({ length: 10 }, (_, i) => ({ id: i }));
  // max_rows=4: every response is capped at 4 rows even though we ask for 5.
  const build = builderFor([flat], { count: 10, capRows: 4 });
  const { data, error } = await fetchAllRows(build, { pageSize: 5 });
  assert.equal(error, null);
  assert.deepEqual(
    data.map((row) => row.id),
    [0, 1, 2, 3, 4, 5, 6, 7, 8, 9],
  );
  assert.deepEqual(
    build.calls,
    [
      [0, 4],
      [4, 8],
      [8, 12],
    ],
    'advance by rows received, not rows requested',
  );
});

test('a query error is returned, not thrown', async () => {
  const build = builderFor([], { error: new Error('boom') });
  const { data, error } = await fetchAllRows(build);
  assert.equal(data, null);
  assert.equal(error.message, 'boom');
});

test('a runaway result fails loudly instead of returning a short list', async () => {
  // Server ignores range() and always answers with a full page.
  const build = () => ({
    range() {
      return Promise.resolve({
        data: Array.from({ length: 5 }, (_, i) => ({ id: i })),
        error: null,
        count: null,
      });
    },
  });
  const { data, error } = await fetchAllRows(build, { pageSize: 5, maxRows: 20 });
  assert.equal(data, null);
  assert.match(error.message, /exceeded 20 rows/);
});
