import test from 'node:test';
import assert from 'node:assert/strict';
import { createParser } from '../../src/lean_llm_serve/ui/static/sse.mjs';

const frame = (obj) => `data: ${JSON.stringify(obj)}\n\n`;
const delta = (t) => frame({ choices: [{ index: 0, delta: { content: t }, finish_reason: null }] });

function feedAll(chunks) {
  const p = createParser();
  return chunks.flatMap((c) => p.feed(c));
}

test('deltas, finish, usage and done', () => {
  const stream = delta('Hel') + delta('lo') + frame({ choices: [{ delta: {}, finish_reason: 'stop' }] }) +
    frame({ choices: [], usage: { total_tokens: 3 } }) + 'data: [DONE]\n\n';
  assert.deepEqual(feedAll([stream]), [
    { type: 'delta', text: 'Hel' },
    { type: 'delta', text: 'lo' },
    { type: 'finish', reason: 'stop' },
    { type: 'usage', usage: { total_tokens: 3 } },
    { type: 'done' },
  ]);
});

test('every split point of the same stream gives the same events', () => {
  const stream = delta('a') + ': keep-alive\n\n' + delta('bé') + 'data: [DONE]\n\n';
  const whole = feedAll([stream]);
  assert.equal(whole.length, 3);
  for (let cut = 0; cut <= stream.length; cut++) {
    assert.deepEqual(feedAll([stream.slice(0, cut), stream.slice(cut)]), whole, `cut at ${cut}`);
  }
  assert.deepEqual(feedAll([...stream]), whole); // one character at a time
});

test('CRLF and lone CR line ends, also split between CR and LF', () => {
  const lf = delta('x') + 'data: [DONE]\n\n';
  const crlf = lf.replaceAll('\n', '\r\n');
  const cr = lf.replaceAll('\n', '\r');
  const expected = [{ type: 'delta', text: 'x' }, { type: 'done' }];
  assert.deepEqual(feedAll([crlf]), expected);
  assert.deepEqual(feedAll([...crlf]), expected);
  assert.deepEqual(feedAll([cr + '\n']), expected);
});

test('comments, other fields and a missing space after the colon', () => {
  const out = feedAll([': hi\n\nevent: message\nid: 7\ndata:{"choices":[{"delta":{"content":"ok"}}]}\n\n']);
  assert.deepEqual(out, [{ type: 'delta', text: 'ok' }]);
});

test('multi-line data is joined with a newline', () => {
  assert.deepEqual(feedAll(['data: {"choices":\ndata: [{"delta":{"content":"z"}}]}\n\n']), [{ type: 'delta', text: 'z' }]);
});

test('in-stream error frame', () => {
  const err = { message: 'm', type: 't', code: 'generation_timeout', param: null };
  assert.deepEqual(feedAll([delta('a'), frame({ error: err }), 'data: [DONE]\n\n']), [
    { type: 'delta', text: 'a' },
    { type: 'error', error: err },
    { type: 'done' },
  ]);
});

test('malformed and non-object frames', () => {
  assert.deepEqual(feedAll(['data: {oops\n\n', 'data: 5\n\n', 'data: [1]\n\n', 'data: null\n\n']), [
    { type: 'malformed' }, { type: 'malformed' }, { type: 'malformed' }, { type: 'malformed' },
  ]);
});

test('an event without a blank line at the end of the stream is dropped', () => {
  assert.deepEqual(feedAll([delta('a') + 'data: {"choices":[{"delta":{"content":"lost"}}]}\n']), [{ type: 'delta', text: 'a' }]);
});

test('empty deltas and a role-only first chunk produce no text event', () => {
  assert.deepEqual(feedAll([frame({ choices: [{ delta: { role: 'assistant' }, finish_reason: null }] }), delta('')]), []);
});

test('finish reason length', () => {
  assert.deepEqual(feedAll([frame({ choices: [{ delta: {}, finish_reason: 'length' }] })]), [{ type: 'finish', reason: 'length' }]);
});
