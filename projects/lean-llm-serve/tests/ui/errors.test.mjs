import test from 'node:test';
import assert from 'node:assert/strict';
import {
  ERROR_CODES, describeError, describeResponse, messageFor, formatWait, networkErrorText, noticeText, parseDays,
} from '../../src/lean_llm_serve/ui/static/errors.mjs';

const FR8 = [
  'unauthenticated', 'forbidden', 'invalid_request', 'unsupported_feature', 'request_too_large', 'not_found',
  'quota_exceeded', 'rate_limit_exceeded', 'queue_full', 'queue_wait_timeout', 'model_warming', 'generation_timeout',
  'structured_output_failed', 'budget_cap_reached', 'internal_error',
];

test('every FR-8 code has a message', () => {
  assert.deepEqual([...ERROR_CODES].sort(), [...FR8].sort());
  for (const code of FR8) {
    const text = messageFor(code, 90);
    assert.ok(text.length > 10 && text.endsWith('.'), code);
    assert.ok(!text.includes('undefined') && !text.includes('[object'), code);
  }
});

test('codes with a retry-after say when to retry', () => {
  assert.match(messageFor('model_warming', 180), /in about 3 minutes/);
  assert.match(messageFor('rate_limit_exceeded', 20), /in about 20 seconds/);
  assert.match(messageFor('queue_full', 1), /in about 1 second\./);
  assert.match(messageFor('queue_wait_timeout', 7200), /in about 2 hours/);
  assert.match(messageFor('quota_exceeded', 5000), /after midnight UTC/);
  assert.match(messageFor('budget_cap_reached', 60), /in about 1 minute/);
  assert.ok(!/Try again/.test(messageFor('model_warming', undefined)));
  assert.ok(!/Try again/.test(messageFor('internal_error', 30)));
});

test('formatWait rounds up', () => {
  assert.equal(formatWait(61), 'in about 2 minutes');
  assert.equal(formatWait(0), 'in about 1 second');
  assert.equal(formatWait(3601), 'in about 2 hours');
});

test('describeError reads the error object and never echoes server text', () => {
  const d = describeError({ code: 'request_too_large', message: 'SECRET-LEAK input is 9 tokens', param: 'messages', type: 'x' });
  assert.equal(d.code, 'request_too_large');
  assert.equal(d.param, 'messages');
  assert.ok(!d.text.includes('SECRET-LEAK'));
  const w = describeError({ code: 'model_warming', retry_after_s: 180 });
  assert.equal(w.retryAfterS, 180);
  assert.match(w.text, /3 minutes/);
});

test('unknown codes, odd shapes, non-JSON bodies and network errors fall back safely', () => {
  for (const bad of [null, undefined, 5, 'x', [], {}, { code: 7 }, { code: 'nope' }, { code: '__proto__' }, { code: 'toString' }]) {
    const d = describeError(bad);
    assert.equal(d.code, null);
    assert.equal(d.text, 'The service returned an error.');
  }
  assert.equal(describeResponse(502, null).text, 'The service returned an unexpected response (HTTP 502).');
  assert.equal(describeResponse(500, { error: { code: 'weird' } }).code, null);
  assert.equal(describeResponse(429, { error: { code: 'queue_full', retry_after_s: 30 } }).code, 'queue_full');
  assert.ok(networkErrorText().length > 10);
});

// ---- notice (R-S-1, R-S-2) ----

const TAIL = 'Prompts are processed by a third-party GPU provider. This conversation is lost when you reload or close the page.';

test('P0 notice with N = 30', () => {
  assert.equal(
    noticeText('P0', '30'),
    `Admin key. Your messages and answers are stored by the service. Answers the service finished are stored for 30 days, even if the connection dropped, and an automatic retry may store a second copy. ${TAIL}`,
  );
});

test('P0 notice with N = 1 says 1 day', () => {
  const t = noticeText('P0', '1');
  assert.match(t, /stored for 1 day, even if the connection dropped/);
  assert.ok(!t.includes('1 days'));
});

test('P0 notice with N = 0 says not stored', () => {
  assert.equal(noticeText('P0', '0'), `Admin key. Your messages and answers are not stored by the service. ${TAIL}`);
});

test('P0 notice with missing or invalid N uses the fallback', () => {
  for (const raw of [undefined, null, '', 'abc', '-1', '99999', '3651', '1.5', ' 7', '07', '1e2', 'NaN', {}]) {
    const t = noticeText('P0', raw);
    assert.match(t, /the operator's retention period \(30 days by default\)/, String(raw));
    assert.ok(!/stored for \d+ days?, even/.test(t), String(raw));
  }
});

test('notice accepts the range 1 to 3650', () => {
  assert.match(noticeText('P0', '3650'), /stored for 3650 days, even if the connection dropped/);
  assert.equal(parseDays('3650'), 3650);
  assert.equal(parseDays('3651'), null);
  assert.equal(parseDays('0'), 0);
  assert.equal(parseDays(7), 7);
});

test('every P0 variant that says stored names messages', () => {
  for (const raw of ['30', '1', '3650', undefined, 'abc', '-1', '99999', '0']) {
    const t = noticeText('P0', raw);
    assert.ok(t.includes('Your messages'), String(raw));
    assert.ok(t.startsWith('Admin key.'), String(raw));
  }
});

test('P1 notice', () => {
  assert.equal(noticeText('P1', '30'), `Invited key. Your messages and answers are not stored by the service. ${TAIL}`);
  assert.equal(noticeText('P1', undefined), noticeText('P1', '7')); // P1 ignores the P0 days
});

test('unknown or missing tier shows both texts', () => {
  for (const tier of [undefined, null, '', 'P2', 'p0']) {
    const t = noticeText(tier, '30');
    assert.ok(t.includes('Admin key.') && t.includes('Invited key.'), String(tier));
    assert.ok(t.includes('for 30 days'));
  }
});
