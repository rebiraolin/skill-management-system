import test from 'node:test';
import assert from 'node:assert/strict';
import {
  friendlyAuthError,
  parseResendWaitSeconds,
  RATE_LIMIT_WAIT_RE,
} from './auth.js';

const err = (message) => ({ message });

test('resend throttle reads as "email already sent", not as a failure', () => {
  const message = friendlyAuthError(
    err('For security purposes, you can only request this after 59 seconds.'),
    'resend',
  );
  assert.match(message, /already sent/);
  assert.match(message, /59s/);
});

test('resend throttle without a number still reads as guidance', () => {
  const message = friendlyAuthError(err('email rate limit exceeded'), 'resend');
  assert.match(message, /already sent|Too many attempts/);
});

test('generic rate-limit phrasing keeps the wait-a-minute advice', () => {
  assert.match(
    friendlyAuthError(
      err('For security purposes, you can only request this once every 60 seconds'),
      'resend',
    ),
    /wait a minute/,
  );
});

test('parseResendWaitSeconds extracts the cooldown seconds', () => {
  assert.equal(
    parseResendWaitSeconds(
      'For security purposes, you can only request this after 59 seconds.',
    ),
    59,
  );
  assert.equal(
    parseResendWaitSeconds(
      'you can only request this after 1,200 seconds',
    ),
    1200,
  );
});

test('parseResendWaitSeconds returns 0 for unrelated messages', () => {
  assert.equal(parseResendWaitSeconds('Invalid login credentials'), 0);
  assert.equal(parseResendWaitSeconds(''), 0);
  assert.equal(parseResendWaitSeconds(undefined), 0);
});

test('RATE_LIMIT_WAIT_RE matches the exact production message', () => {
  assert.equal(
    RATE_LIMIT_WAIT_RE.test(
      'For security purposes, you can only request this after 59 seconds.',
    ),
    true,
  );
  assert.equal(
    RATE_LIMIT_WAIT_RE.test('you can only request this once every 60 seconds'),
    false,
  );
});
