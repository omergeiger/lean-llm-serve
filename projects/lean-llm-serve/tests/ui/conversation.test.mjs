import test from 'node:test';
import assert from 'node:assert/strict';
import { Conversation, NOTE_CUT } from '../../src/lean_llm_serve/ui/static/conversation.mjs';
import { trim } from '../../src/lean_llm_serve/ui/static/trim.mjs';

function chat(...turns) {
  const c = new Conversation();
  for (const [q, answer, state] of turns) {
    c.addUser(q);
    if (answer !== undefined) {
      const item = c.startAssistant();
      item.content = answer;
      c.finish(item, state || 'done');
    }
  }
  return c;
}

test('messages map 1:1 to the roles and contents', () => {
  const c = chat(['hi', 'hello'], ['more']);
  assert.deepEqual(c.messages(), [
    { role: 'user', content: 'hi' }, { role: 'assistant', content: 'hello' }, { role: 'user', content: 'more' },
  ]);
  assert.equal(c.isEmpty, false);
  assert.ok(new Conversation().isEmpty);
});

test('a stopped partial answer is sent; a failed one is not', () => {
  const stopped = chat(['q1', 'par', 'stopped'], ['q2']);
  assert.deepEqual(stopped.messages().map((m) => m.content), ['q1', 'par', 'q2']);
  const failed = chat(['q1', 'par', 'failed'], ['q2']);
  assert.deepEqual(failed.messages().map((m) => m.content), ['q1', 'q2']);
});

test('streaming and empty assistant items and notes are never sent', () => {
  const c = chat(['q']);
  c.startAssistant();
  c.addNote('hello note');
  assert.deepEqual(c.messages(), [{ role: 'user', content: 'q' }]);
  const e = chat(['q', '', 'stopped']);
  assert.deepEqual(e.messages(), [{ role: 'user', content: 'q' }]);
});

test('finish records the finish reason', () => {
  const c = new Conversation();
  const item = c.startAssistant();
  item.content = 'x';
  c.finish(item, 'done', 'length');
  assert.equal(item.finishReason, 'length');
});

test('regenerate and retry drop everything after the last user message', () => {
  const c = chat(['q1', 'a1'], ['q2', 'a2']);
  c.addNote('n');
  assert.equal(c.dropAfterLastUser(), true);
  assert.deepEqual(c.items.map((m) => m.content), ['q1', 'a1', 'q2']);
  assert.deepEqual(c.messages().map((m) => m.content), ['q1', 'a1', 'q2']);
  assert.equal(new Conversation().dropAfterLastUser(), false);
  const failed = chat(['q', 'part', 'failed']);
  failed.dropAfterLastUser();
  assert.equal(failed.items.length, 1);
});

test('cutOldest marks the oldest sent turns, dims them and adds one note', () => {
  const c = chat(['q1', 'a1'], ['q2', 'a2'], ['q3']);
  const kept = trim(c.messages(), { tokens: 100, limit: 30 });
  c.cutOldest(kept.dropped);
  assert.deepEqual(c.messages(), kept.messages);
  const states = c.items.map((m) => m.state);
  assert.deepEqual(states.slice(0, kept.dropped), Array(kept.dropped).fill('cut'));
  const notes = c.items.filter((m) => m.role === 'note');
  assert.equal(notes.length, 1);
  assert.equal(notes[0].content, NOTE_CUT);
  assert.equal(c.items[kept.dropped].role, 'note'); // right after the dropped turns
  assert.equal(c.items.filter((m) => m.state === 'cut').length, kept.dropped);
});

test('a second cut replaces the note instead of stacking notes', () => {
  const c = chat(['q1', 'a1'], ['q2', 'a2'], ['q3']);
  c.cutOldest(2);
  c.cutOldest(2);
  assert.equal(c.items.filter((m) => m.content === NOTE_CUT).length, 1);
  assert.deepEqual(c.messages().map((m) => m.content), ['q3']);
});

test('cutOldest(0) adds no note', () => {
  const c = chat(['q']);
  c.cutOldest(0);
  assert.equal(c.items.length, 1);
});

test('clear empties the conversation', () => {
  const c = chat(['q', 'a']);
  c.clear();
  assert.ok(c.isEmpty);
  assert.deepEqual(c.messages(), []);
});

test('TurnGate: a token is live only until the next begin or invalidate (newChat race)', async () => {
  const { TurnGate } = await import('../../src/lean_llm_serve/ui/static/conversation.mjs');
  const g = new TurnGate();
  const a = g.begin();
  assert.equal(g.isLive(a), true);
  g.invalidate(); // newChat while turn a is still unwinding
  assert.equal(g.isLive(a), false);
  const b = g.begin(); // a new turn starts in that window
  assert.equal(g.isLive(b), true);
  assert.equal(g.isLive(a), false); // a's late events and finally block are ignored
});
