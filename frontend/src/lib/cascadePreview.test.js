import test from 'node:test';
import assert from 'node:assert/strict';
import { previewCascade, previewBatchCascade } from './cascadePreview.js';

// a -> b -> c chain (a is prerequisite of b at L2, b of c at L3),
// plus a diamond branch d -> c at L1. Mirrors backend cascade tests.
const links = [
  { source: 'a', target: 'b', kind: 'requires', required_level: 2 },
  { source: 'b', target: 'c', kind: 'requires', required_level: 3 },
  { source: 'd', target: 'c', kind: 'requires', required_level: 1 },
  { source: 'c', target: 'e', kind: 'related', required_level: 5 },
];

test('setting a skill bumps short prerequisites transitively', () => {
  const { changes, finalLevels } = previewCascade(links, { a: 1 }, 'c', 3);
  const bump = Object.fromEntries(changes.filter(c => !c.isDirect).map(c => [c.skill, c.newLevel]));
  // d is a direct prerequisite of c too (edge requires L1), it is bumped from 0.
  assert.deepEqual(bump, { a: 2, b: 3, d: 1 });
  assert.equal(finalLevels.a, 2);
  assert.equal(finalLevels.b, 3);
  assert.equal(finalLevels.c, 3);
  assert.equal(finalLevels.d, 1);
});

test('related edges never cascade', () => {
  const { changes } = previewCascade(links, { c: 1 }, 'c', 3);
  assert.ok(!changes.some(c => c.skill === 'e'), 'related successor must stay untouched');
});

test('removing a skill removes unmet dependents transitively', () => {
  const { changes, finalLevels } = previewCascade(links, { a: 2, b: 3, c: 3 }, 'b', 0);
  const removed = changes.filter(c => c.newLevel === 0).map(c => c.skill);
  assert.deepEqual(removed.sort(), ['b', 'c']); // c lost its b prereq; d edge alone is not enough
  assert.equal(finalLevels.c, undefined);
  assert.equal(finalLevels.a, 2);
});

test('lowering a skill drops dependents and re-bumps prerequisites', () => {
  const { finalLevels, changes } = previewCascade(links, { a: 2, b: 3, c: 3 }, 'a', 1);
  assert.equal(finalLevels.b, undefined, 'b loses its a prereq');
  assert.equal(finalLevels.c, undefined, 'c loses b');
  const bumpA = changes.find(c => c.skill === 'a' && c.isDirect);
  assert.equal(bumpA.newLevel, 1);
});

test('setting the same level is a no-op', () => {
  const { changes, finalLevels } = previewCascade(links, { a: 2 }, 'a', 2);
  assert.deepEqual(changes, []);
  assert.deepEqual(finalLevels, { a: 2 });
});

test('batch preview folds in prerequisite order and reports only cascade changes', () => {
  const { changes, finalLevels } = previewBatchCascade(links, { a: 1 }, { a: 2, c: 3 });
  const bump = Object.fromEntries(changes.map(c => [c.skill, c.newLevel]));
  assert.deepEqual(bump, { b: 3, d: 1 }); // a and c raised directly; b and d auto-bumped
  assert.equal(finalLevels.a, 2);
  assert.equal(finalLevels.b, 3);
  assert.equal(finalLevels.c, 3);
  assert.equal(finalLevels.d, 1);
});

test('batch preview is order-independent when given a topo index', () => {
  const forward = previewBatchCascade(links, { a: 1 }, { c: 3, a: 2 });
  const ordered = previewBatchCascade(links, { a: 1 }, { c: 3, a: 2 }, { a: 0, b: 1, c: 2, d: 0, e: 3 });
  assert.deepEqual(forward.finalLevels, ordered.finalLevels);
  assert.deepEqual(ordered.finalLevels, { a: 2, b: 3, c: 3, d: 1 });
});
