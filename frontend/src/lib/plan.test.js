import test from 'node:test';
import assert from 'node:assert/strict';
import { buildParseSummary, groupRequirements, pickNextUp, resolveSelectedPlan, suggestedOptions } from './plan.js';

test('buildParseSummary: empty for null result', () => {
  assert.equal(buildParseSummary(null), '');
});

test('buildParseSummary: singular/plural and all sections', () => {
  const one = buildParseSummary({ skills_added: 1 });
  assert.equal(one, 'Resume parsed: 1 skill added');

  const full = buildParseSummary({
    skills_added: 3,
    profile_items_added: { experience: 2, education: 1 },
    profile_warning: 'Profile auto-fill could not finish.',
    unmatched_labels: ['TensorFlow', 'Airflow'],
  });
  assert.match(full, /3 skills added/);
  assert.match(full, /3 profile details filled in/);
  assert.match(full, /Profile auto-fill could not finish\./);
  assert.match(full, /2 mentioned skills could not be matched/);
});

const graphData = {
  nodeById: {
    git: { id: 'git', label: 'Git' },
    python: { id: 'python', label: 'Python' },
    django: { id: 'django', label: 'Django' },
    api: { id: 'api', label: 'API Design' },
  },
  links: [
    { source: 'git', target: 'django', kind: 'requires', required_level: 2 },
    { source: 'python', target: 'django', kind: 'requires', required_level: 3 },
    { source: 'git', target: 'api', kind: 'requires', required_level: 1 },
  ],
};

// buildRoadmap-shaped rows
const rows = [
  { id: 'git', label: 'Git', required: 2, current: 2, met: true, unlocked: true, tier: 0, unlockScore: 2 },
  { id: 'python', label: 'Python', required: 3, current: 1, met: false, unlocked: true, tier: 0, unlockScore: 1 },
  { id: 'django', label: 'Django', required: 4, current: 0, met: false, unlocked: false, tier: 1, unlockScore: 0 },
  { id: 'api', label: 'API Design', required: 2, current: 0, met: false, unlocked: true, tier: 1, unlockScore: 0 },
];

test('groupRequirements buckets rows and annotates the closest blocker', () => {
  const groups = groupRequirements(rows, graphData, { git: 2, python: 1 });
  assert.deepEqual(groups.met.map(r => r.id), ['git']);
  assert.deepEqual(groups.inProgress.map(r => r.id), ['python']);
  assert.deepEqual(groups.ready.map(r => r.id), ['api']);
  assert.deepEqual(groups.locked.map(r => r.id), ['django']);
  assert.deepEqual(groups.locked[0].blockedBy, { label: 'Python', required: 3, current: 1 });
});

test('pickNextUp prefers the smallest gap, then unlock score', () => {
  const next = pickNextUp(rows, 2);
  // python and api both need 2 more levels; python unlocks more downstream
  assert.deepEqual(next.map(r => r.id), ['python', 'api']);
});

test('resolveSelectedPlan matches the picked stack option', () => {
  const plans = [
    { label: 'FastAPI', stack_options: { 'backend stack': 'FastAPI' }, missing_count: 3 },
    { label: 'Django', stack_options: { 'backend stack': 'Django' }, missing_count: 5 },
  ];
  const picked = resolveSelectedPlan(plans, { 'backend stack': 'Django' });
  assert.equal(picked.plan.label, 'Django');
  assert.equal(picked.matched, true);
});

test('resolveSelectedPlan falls back to the best plan for empty or unknown picks', () => {
  const plans = [
    { label: 'FastAPI', stack_options: { g: 'FastAPI' }, missing_count: 3 },
    { label: 'Django', stack_options: { g: 'Django' }, missing_count: 5 },
  ];
  assert.equal(resolveSelectedPlan(plans, {}).plan.label, 'FastAPI');
  assert.equal(resolveSelectedPlan(plans, { g: 'Nope' }).plan.label, 'FastAPI');
  assert.equal(resolveSelectedPlan([], {}).plan, null);
});

test('suggestedOptions reads the best plan', () => {
  assert.deepEqual(suggestedOptions([{ stack_options: { g: 'Django' } }]), { g: 'Django' });
  assert.deepEqual(suggestedOptions([]), {});
});
