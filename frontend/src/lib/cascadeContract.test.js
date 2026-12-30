/* Cross-language cascade contract - the frontend half.

   shared/fixtures/cascade_cases.json is the single source of truth for how a
   skill-level edit cascades. The backend asserts the same file in
   backend/tests/test_cascade_contract.py; if the preview and the persisted
   result ever disagree, one of those two suites fails first. See that file's
   docstring for the full rationale. */
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { previewCascade, previewBatchCascade } from './cascadePreview.js';

const fixture = JSON.parse(
  readFileSync(
    new URL('../../../shared/fixtures/cascade_cases.json', import.meta.url),
    'utf8',
  ),
);
const { links, topo_order: topoOrder } = fixture.graph;
const orderIndex = Object.fromEntries(topoOrder.map((key, i) => [key, i]));

for (const single of fixture.single_cases) {
  test(`cascade contract (single): ${single.name}`, () => {
    const { changes, finalLevels } = previewCascade(
      links,
      single.levels,
      single.skill,
      single.new_level,
    );
    assert.deepEqual(finalLevels, single.expect_final);
    const actual = Object.fromEntries(
      changes.map((change) => [
        change.skill,
        { new_level: change.newLevel, is_direct: change.isDirect },
      ]),
    );
    assert.deepEqual(actual, single.expect_changes);
    for (const untouched of single.expect_untouched || []) {
      assert.equal(finalLevels[untouched], undefined);
    }
  });
}

for (const batch of fixture.batch_cases) {
  test(`cascade contract (batch): ${batch.name}`, () => {
    const { finalLevels, conflicts } = previewBatchCascade(
      links,
      batch.levels,
      batch.edits,
      orderIndex,
    );
    assert.deepEqual(finalLevels, batch.expect_final);
    assert.deepEqual(conflicts, batch.expect_conflicts);
  });
}

/* invalid_cases are backend-only on purpose: the preview never persists and
   validates on save, so it deliberately has no unknown/aspect guard to keep
   in sync. If the backend ever gains a *new* rejection rule that should also
   be visible in the preview, add it to previewBatchCascade and promote the
   case here. */
test('backend-only invalid cases stay out of the preview contract', () => {
  assert.ok(Array.isArray(fixture.invalid_cases));
  assert.ok(fixture.invalid_cases.length > 0);
});
