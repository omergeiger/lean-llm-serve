import test from 'node:test';
import assert from 'node:assert/strict';
import { decide, MAX_RETRIES } from '../../src/lean_llm_serve/ui/static/retry.mjs';

const ok = (engine) => ({ status: 200, body: { status: 'ok', engine } });
const base = { fresh: ok('waking'), retries: 0, elapsedS: 10, retryAfterS: 180, stopped: false };
const d = (o) => decide({ ...base, ...o });

test('fresh waking and ready continue', () => {
  assert.equal(d({ fresh: ok('waking') }), 'retry');
  assert.equal(d({ fresh: ok('ready') }), 'retry');
});

test('every other readiness result stops (fail closed)', () => {
  const cases = {
    asleep: ok('asleep'),
    draining: ok('draining'),
    'Ready': ok('Ready'),
    'WAKING': ok('WAKING'),
    empty: ok(''),
    number: ok(1),
    'null engine': ok(null),
    'missing engine': { status: 200, body: { status: 'ok' } },
    'non-JSON body': { status: 200, body: null },
    'array body': { status: 200, body: [] },
    'string body': { status: 200, body: 'ready' },
    'HTTP 503': { status: 503, body: { engine: 'ready' } },
    'HTTP 201': { status: 201, body: { engine: 'ready' } },
    'status as string': { status: '200', body: { engine: 'ready' } },
    'fetch error (null)': null,
    'fetch error (undefined)': undefined,
  };
  for (const [name, fresh] of Object.entries(cases)) assert.equal(d({ fresh }), 'stop', name);
});

test('a stale waking poll does not matter: only the fresh result counts', () => {
  const stale = ok('waking');
  assert.equal(d({ fresh: stale }), 'retry');
  assert.equal(d({ fresh: ok('asleep') }), 'stop'); // the fetch made right before the retry said asleep
});

test('ready flapping to asleep stops', () => {
  assert.equal(d({ fresh: ok('ready'), retries: 1 }), 'retry');
  assert.equal(d({ fresh: ok('asleep'), retries: 2 }), 'stop');
});

test('at most 5 automatic retries: the 6th is refused', () => {
  for (let r = 0; r < MAX_RETRIES; r++) assert.equal(d({ retries: r }), 'retry', `retry number ${r + 1}`);
  assert.equal(MAX_RETRIES, 5);
  assert.equal(d({ retries: 5 }), 'stop');
  assert.equal(d({ retries: 6 }), 'stop');
  assert.equal(d({ retries: NaN }), 'stop');
});

test('time limit is 300 s plus the retry-after hint', () => {
  assert.equal(d({ elapsedS: 480, retryAfterS: 180 }), 'retry');
  assert.equal(d({ elapsedS: 480.5, retryAfterS: 180 }), 'stop');
  assert.equal(d({ elapsedS: 300, retryAfterS: 0 }), 'retry');
  assert.equal(d({ elapsedS: 301, retryAfterS: 0 }), 'stop');
  assert.equal(d({ elapsedS: 301, retryAfterS: undefined }), 'stop');
  assert.equal(d({ elapsedS: 301, retryAfterS: -50 }), 'stop');
  assert.equal(d({ elapsedS: NaN }), 'stop');
});

test('Stop wins over everything', () => {
  assert.equal(d({ stopped: true, fresh: ok('ready') }), 'stop');
});

test('the retry-after hint is clamped to 600 s in the time limit', () => {
  assert.equal(d({ elapsedS: 900, retryAfterS: 1e9 }), 'retry');
  assert.equal(d({ elapsedS: 900.5, retryAfterS: 1e9 }), 'stop');
});
