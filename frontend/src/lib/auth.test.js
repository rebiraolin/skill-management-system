import test from 'node:test';
import assert from 'node:assert/strict';
import {
  friendlyAuthError,
  isUnconfirmedError,
  isEmailUnconfirmed,
  authConfirmRedirect,
  passwordStrength,
  isPasswordStrong,
  savePendingVerification,
  loadPendingVerification,
  clearPendingVerification,
  isEmailMarkedVerified,
  markEmailVerified,
  setServerEnforcesVerification,
  serverEnforcesVerification,
} from './auth.js';

function fakeStorage() {
  const store = new Map();
  return {
    getItem: (k) => (store.has(k) ? store.get(k) : null),
    setItem: (k, v) => store.set(k, String(v)),
    removeItem: (k) => store.delete(k),
  };
}

const err = (message) => ({ message });

test('invalid credentials map to a generic login message', () => {
  assert.equal(
    friendlyAuthError(err('Invalid login credentials'), 'login'),
    'Invalid email or password.',
  );
});

test('duplicate signup points at login', () => {
  assert.match(
    friendlyAuthError(err('User already registered'), 'signup'),
    /already exists/,
  );
});

test('unconfirmed email asks for verification, per mode', () => {
  assert.match(
    friendlyAuthError(err('Email not confirmed'), 'login'),
    /verify your email/,
  );
});

test('expired/invalid links ask for a fresh one', () => {
  assert.match(
    friendlyAuthError(err('Token has expired or is invalid'), 'verify'),
    /invalid or has expired/,
  );
  assert.match(
    friendlyAuthError(err('otp_expired: Email link is invalid or has expired'), 'reset'),
    /invalid or has expired/,
  );
});

test('rate limits ask the user to wait', () => {
  assert.match(
    friendlyAuthError(
      err('For security purposes, you can only request this once every 60 seconds'),
      'resend',
    ),
    /wait a minute/,
  );
  assert.match(
    friendlyAuthError(err('email rate limit exceeded'), 'forgot'),
    /wait a minute/,
  );
});

test('already-confirmed resend points at login', () => {
  assert.match(
    friendlyAuthError(err('User already confirmed'), 'resend'),
    /already verified/,
  );
});

test('unknown errors keep the server detail with a mode prefix', () => {
  assert.equal(
    friendlyAuthError(err('Something odd happened'), 'forgot'),
    'Unable to send reset link: Something odd happened',
  );
  assert.equal(
    friendlyAuthError(err('Something odd happened'), 'reset'),
    'Unable to update password: Something odd happened',
  );
  assert.equal(
    friendlyAuthError(undefined, 'login'),
    'Unable to log in: Authentication failed. Please try again.',
  );
});

test('isUnconfirmedError detects only confirmation failures', () => {
  assert.ok(isUnconfirmedError(err('Email not confirmed')));
  assert.ok(isUnconfirmedError(err('email_not_confirmed')));
  assert.ok(!isUnconfirmedError(err('Invalid login credentials')));
  assert.ok(!isUnconfirmedError(undefined));
});

test('isEmailUnconfirmed reads confirmation timestamps', () => {
  assert.ok(isEmailUnconfirmed({ email_confirmed_at: null }));
  assert.ok(isEmailUnconfirmed({ email_confirmed_at: '' }));
  assert.ok(!isEmailUnconfirmed({ email_confirmed_at: '2026-01-01T00:00:00Z' }));
  assert.ok(!isEmailUnconfirmed({ confirmed_at: '2026-01-01T00:00:00Z' }));
  // Fail-open on unknown shapes so an SDK change cannot lock everyone out.
  assert.ok(!isEmailUnconfirmed({ id: '123' }));
  assert.ok(isEmailUnconfirmed(null));
  assert.ok(isEmailUnconfirmed(undefined));
});

test('authConfirmRedirect targets /auth/confirm', () => {
  assert.equal(
    authConfirmRedirect('https://app.example.com'),
    'https://app.example.com/auth/confirm',
  );
});

test('passwordStrength scores each requirement', () => {
  const weak = passwordStrength('abc');
  assert.equal(weak.score, 1);
  assert.equal(weak.valid, false);
  assert.deepEqual(
    weak.checks.map((c) => c.passed),
    [false, true, false, false, false],
  );

  const missingSymbol = passwordStrength('Abcdef12');
  assert.equal(missingSymbol.score, 4);
  assert.equal(missingSymbol.valid, false);
  assert.equal(missingSymbol.label, 'Strong');

  const strong = passwordStrength('Abcdef1!');
  assert.equal(strong.score, 5);
  assert.equal(strong.valid, true);
  assert.equal(strong.label, 'Very strong');

  const empty = passwordStrength('');
  assert.equal(empty.score, 0);
  assert.equal(empty.valid, false);
  assert.equal(empty.label, 'Too weak');
});

test('isPasswordStrong gates submit', () => {
  assert.ok(!isPasswordStrong('password'));
  assert.ok(!isPasswordStrong('PASSWORD1'));
  assert.ok(!isPasswordStrong('Pass1!'));
  assert.ok(isPasswordStrong('Correct-horse9'));
  assert.ok(!isPasswordStrong(undefined));
});

test('pending verification round-trips through storage', () => {
  const sessionStorage = fakeStorage();
  globalThis.window = { sessionStorage, localStorage: fakeStorage() };
  try {
    assert.equal(loadPendingVerification(), null);
    savePendingVerification({
      email: 'A@Example.com',
      codeSent: true,
      context: 'login',
    });
    assert.deepEqual(loadPendingVerification(), {
      email: 'A@Example.com',
      codeSent: true,
      context: 'login',
    });
    // Unknown contexts fall back to signup; missing codeSent defaults
    // to the code UI.
    savePendingVerification({ email: 'b@x.co', context: 'weird' });
    assert.deepEqual(loadPendingVerification(), {
      email: 'b@x.co',
      codeSent: true,
      context: 'signup',
    });
    clearPendingVerification();
    assert.equal(loadPendingVerification(), null);
    // Corrupt payloads never crash the page.
    sessionStorage.setItem('skillgraph:pending-verification', '{oops');
    assert.equal(loadPendingVerification(), null);
    sessionStorage.setItem('skillgraph:pending-verification', '{"email":""}');
    assert.equal(loadPendingVerification(), null);
  } finally {
    delete globalThis.window;
  }
});

test('server-enforcement flag defaults to unknown (enforce browser check)', () => {
  assert.equal(serverEnforcesVerification(), false);
  setServerEnforcesVerification(true); // no window: must not throw
  assert.equal(serverEnforcesVerification(), false);
  globalThis.window = { sessionStorage: fakeStorage(), localStorage: fakeStorage() };
  try {
    assert.equal(serverEnforcesVerification(), false);
    setServerEnforcesVerification(true);
    assert.equal(serverEnforcesVerification(), true);
    setServerEnforcesVerification(false);
    assert.equal(serverEnforcesVerification(), false);
    globalThis.window.localStorage.setItem('skillgraph:server-verification', 'junk');
    assert.equal(serverEnforcesVerification(), false);
  } finally {
    delete globalThis.window;
  }
});

test('verified-email marker is case-insensitive and safe without storage', () => {
  assert.equal(isEmailMarkedVerified('a@x.co'), false);
  markEmailVerified(undefined); // must not throw
  globalThis.window = { sessionStorage: fakeStorage(), localStorage: fakeStorage() };
  try {
    assert.equal(isEmailMarkedVerified('A@X.co'), false);
    markEmailVerified('A@X.co');
    assert.equal(isEmailMarkedVerified('a@x.co'), true);
    markEmailVerified('a@x.co'); // idempotent
    assert.equal(isEmailMarkedVerified(''), false);
  } finally {
    delete globalThis.window;
  }
});
