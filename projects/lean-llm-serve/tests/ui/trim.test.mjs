import test from 'node:test';
import assert from 'node:assert/strict';
import { parseLimit, trim, MAX_RECUTS } from '../../src/lean_llm_serve/ui/static/trim.mjs';

const u = (c) => ({ role: 'user', content: c });
const a = (c) => ({ role: 'assistant', content: c });
const chars = (ms) => ms.reduce((n, m) => n + m.content.length, 0);

test('parseLimit reads the M1 message (sample from the server)', () => {
  assert.deepEqual(parseLimit('input is 8123 tokens; the P1 input limit is 6144'), { tokens: 8123, limit: 6144 });
  assert.deepEqual(parseLimit('input is 70 tokens; the P0 input limit is 60'), { tokens: 70, limit: 60 });
  for (const bad of [null, undefined, 5, '', 'too big', 'input is x tokens; the P1 input limit is 3', 'input is 0 tokens; the P1 input limit is 0']) {
    assert.equal(parseLimit(bad), null);
  }
});

test('keeps the newest whole pairs within 90% of total x limit/tokens', () => {
  const ms = [u('a'.repeat(100)), a('b'.repeat(100)), u('c'.repeat(100)), a('d'.repeat(100)), u('e'.repeat(100)), a('f'.repeat(100)), u('g'.repeat(100))];
  const r = trim(ms, { tokens: 700, limit: 350 }); // total 700 chars, budget 0.9 * 350 = 315
  assert.equal(r.messages.length, 3); // last user + one pair = 300 chars
  assert.deepEqual(r.messages, ms.slice(4));
  assert.equal(r.dropped, 4);
  assert.ok(chars(r.messages) <= 315);
  assert.equal(r.onlyLast, false);
});

test('always keeps the last user message, even when it alone is over budget', () => {
  const ms = [u('x'.repeat(10)), a('y'.repeat(10)), u('z'.repeat(1000))];
  const r = trim(ms, { tokens: 2000, limit: 100 });
  assert.deepEqual(r.messages, [ms[2]]);
  assert.equal(r.onlyLast, true);
  assert.equal(r.dropped, 2);
});

test('a single message stays and is flagged onlyLast', () => {
  const r = trim([u('hello')], { tokens: 10, limit: 5 });
  assert.deepEqual(r.messages, [u('hello')]);
  assert.equal(r.dropped, 0);
  assert.equal(r.onlyLast, true);
});

test('without server numbers half of the text is kept', () => {
  const ms = [u('a'.repeat(100)), a('b'.repeat(100)), u('c'.repeat(100)), a('d'.repeat(100)), u('e'.repeat(100))];
  const r = trim(ms, null);
  assert.ok(chars(r.messages) <= 0.45 * 500);
  assert.equal(r.messages.at(-1), ms.at(-1));
  assert.equal(trim(ms, { tokens: 10, limit: 20 }).messages.length, r.messages.length); // limit above tokens: same fallback
});

test('repeated cuts shrink the conversation each time', () => {
  let ms = [];
  for (let i = 0; i < 20; i++) ms.push(u('q'.repeat(50)), a('r'.repeat(50)));
  ms.push(u('last'));
  let prev = ms.length;
  for (let k = 0; k < MAX_RECUTS; k++) {
    ms = trim(ms, { tokens: 1000, limit: 600 }).messages;
    assert.ok(ms.length < prev);
    prev = ms.length;
  }
  assert.equal(MAX_RECUTS, 3);
  assert.equal(ms.at(-1).content, 'last');
});

test('never splits a pair and never starts on an assistant turn', () => {
  const ms = [u('a'), a('b'), u('c'), a('d'), u('e')];
  for (let limit = 1; limit < 20; limit++) {
    const r = trim(ms, { tokens: 20, limit });
    assert.equal(r.messages[0].role, 'user');
    assert.equal(r.messages.at(-1).role, 'user');
  }
});

test('no user message: nothing to cut', () => {
  const r = trim([a('x')], { tokens: 10, limit: 5 });
  assert.equal(r.dropped, 0);
});
