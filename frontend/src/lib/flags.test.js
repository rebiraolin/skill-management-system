import test from 'node:test';
import assert from 'node:assert/strict';
import { readFlag, writeFlag, onboardingDoneKey, spotlightUsedKey } from './flags.js';

/* readFlag hits `window.localStorage` lazily, so each test installs a fake
   window and removes it afterwards (node --test isolates files per process,
   but keeping the global tidy inside a file costs nothing). */
function withStorage(store, fn) {
  globalThis.window = {
    localStorage: {
      getItem: (key) => (key in store ? store[key] : null),
      setItem: (key, value) => {
        store[key] = String(value);
      },
      removeItem: (key) => {
        delete store[key];
      },
    },
  };
  try {
    return fn(store);
  } finally {
    delete globalThis.window;
  }
}

function withBrokenStorage(fn) {
  globalThis.window = {
    localStorage: {
      getItem() {
        throw new Error('storage disabled');
      },
      setItem() {
        throw new Error('storage disabled');
      },
      removeItem() {
        throw new Error('storage disabled');
      },
    },
  };
  try {
    return fn();
  } finally {
    delete globalThis.window;
  }
}

/* The regression guard: an absent key must read as OFF (flag never set),
   NOT as the storage-failure fallback. The three onboarding reads pass
   `true` as the fallback ("storage broken -> pretend already handled, do
   not nag"); treating a brand-new user's empty storage the same way hid
   the tour and the getting-started checklist from EVERY new account. */
test('absent key reads as off even with a truthy fallback', () => {
  withStorage({}, () => {
    assert.equal(readFlag(onboardingDoneKey('user-1'), true), false);
    assert.equal(readFlag('onboarding-dismissed:user-1', true), false);
    assert.equal(readFlag(spotlightUsedKey('user-1'), true), false);
    assert.equal(readFlag('never-written'), false);
  });
});

test('stored "1" reads as on, any other value as off', () => {
  withStorage({ a: '1', b: '0', c: 'something-else' }, () => {
    assert.equal(readFlag('a', false), true);
    assert.equal(readFlag('b', true), false);
    assert.equal(readFlag('c', true), false);
  });
});

test('unavailable storage falls back to the caller default', () => {
  withBrokenStorage(() => {
    assert.equal(readFlag(onboardingDoneKey('user-1'), true), true);
    assert.equal(readFlag('some-flag'), false);
  });
});

test('writeFlag persists "1" and clearing removes the key', () => {
  withStorage({}, (store) => {
    writeFlag('flag', true);
    assert.equal(store.flag, '1');
    assert.equal(readFlag('flag', true), true);
    writeFlag('flag', false);
    assert.equal('flag' in store, false);
    assert.equal(readFlag('flag', true), false);
  });
});

test('writeFlag is a no-op when storage is unavailable', () => {
  withBrokenStorage(() => {
    assert.doesNotThrow(() => writeFlag('flag', true));
  });
});
