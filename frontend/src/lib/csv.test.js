import test from 'node:test';
import assert from 'node:assert/strict';
import { toCsv, csvCell } from './csv.js';
import { lndReportRows } from './lndCsv.js';

test('csvCell quotes only what RFC 4180 requires', () => {
  assert.equal(csvCell('Python'), 'Python');
  assert.equal(csvCell(null), '');
  assert.equal(csvCell(undefined), '');
  assert.equal(csvCell(42), '42');
  assert.equal(csvCell('a,b'), '"a,b"');
  assert.equal(csvCell('say "hi"'), '"say ""hi"""');
  assert.equal(csvCell('line\nbreak'), '"line\nbreak"');
  assert.equal(csvCell(' padded '), '" padded "');
});

test('toCsv joins rows with CRLF', () => {
  assert.equal(toCsv([['a', 'b'], ['c', 'd']]), 'a,b\r\nc,d');
});

test('report flattens every populated table with dashboard titles', () => {
  const report = {
    overview: { employee_count: 12, role_count: 3, total_skills: 40 },
    expertise_depth: { novice: 4, independent: 6, expert: 2, total: 12 },
    role_pipeline: [
      { name: 'Backend Engineer', ready: 1, close: 2, gap: 3, far: 0,
        total: 6, min_missing: 1, gap_points: 4.5, employees_with_gaps: 5 },
    ],
    gap_demand: [{ skill: 'python', label: 'Python', demand: 6, short_count: 3, gap_points: 5 }],
    distribution: [{ skill: 'python', label: 'Python', counts: [1, 2, 3, 4, 5, 6] }],
    level_histogram: { counts: [0, 1, 2, 3, 4, 5], employees_without_skills: 2 },
    // deliberately absent: internal_mobility, bus_factor, top_held, ...
  };

  const rows = lndReportRows(report);
  const text = rows.map((row) => row.join('|'));

  assert.ok(text.includes('L&D workforce report'));
  assert.ok(text.includes('Employees|12'));
  assert.ok(text.includes('Workforce overview'));
  assert.ok(text.includes('Role readiness pipeline'));
  assert.ok(text.includes('Backend Engineer|1|2|3|0|6|1|4.5|5'));
  assert.ok(text.includes('Target-role training needs'));
  assert.ok(text.includes('Python|6|3|5'));
  assert.ok(text.includes('Skill|L0|L1|L2|L3|L4|L5'));
  assert.ok(text.includes('Python|1|2|3|4|5|6'));
  assert.ok(text.includes('L0|0'), 'histogram rows are labelled L0..');
  assert.ok(
    !text.includes('Internal mobility'),
    'empty tables are skipped rather than exported as headers with no rows',
  );
});

test('an empty report still produces the header block', () => {
  const rows = lndReportRows({});
  assert.equal(rows[0][0], 'L&D workforce report');
  assert.ok(rows.some((row) => row[0] === 'Workforce overview'));
});
