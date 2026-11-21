// The ordered conversation: [{role, content, state}] mapping 1:1 to the messages sent (M2 can add fields).
// role: 'user' | 'assistant' | 'note'.
// state: 'done' | 'streaming' | 'stopped' | 'failed' | 'cut' | 'note'
//   cut = left out of what is sent by "continue with recent turns only"; note = a visible note, never sent.
// Pure: no DOM.

export const NOTE_CUT = 'earlier turns were left out of what is sent';

// What goes to the server: user turns, and assistant turns that finished or were stopped by the user.
// Failed, streaming, cut and note items are never sent (a failed partial answer is replaced by Retry).
function sendable(item) {
  if (item.state === 'cut' || item.role === 'note') return false;
  if (item.role === 'user') return true;
  return item.role === 'assistant' && (item.state === 'done' || item.state === 'stopped') && item.content !== '';
}

export class Conversation {
  constructor() {
    this.items = [];
  }

  get isEmpty() {
    return this.items.length === 0;
  }

  addUser(text) {
    const item = { role: 'user', content: text, state: 'done' };
    this.items.push(item);
    return item;
  }

  startAssistant() {
    const item = { role: 'assistant', content: '', state: 'streaming' };
    this.items.push(item);
    return item;
  }

  // state: 'done' | 'stopped' | 'failed'; finishReason is kept for the "length" note.
  finish(item, state, finishReason) {
    item.state = state;
    if (finishReason) item.finishReason = finishReason;
  }

  addNote(text) {
    const item = { role: 'note', content: text, state: 'note' };
    this.items.push(item);
    return item;
  }

  messages() {
    return this.items.filter(sendable).map((m) => ({ role: m.role, content: m.content }));
  }

  // Marks the `count` oldest sendable items as cut and puts one note after them (replacing an older note).
  cutOldest(count) {
    this.items = this.items.filter((m) => !(m.role === 'note' && m.content === NOTE_CUT));
    let left = count;
    let last = -1;
    this.items.forEach((m, i) => {
      if (left > 0 && sendable(m)) {
        m.state = 'cut';
        left--;
        last = i;
      }
    });
    if (last !== -1) this.items.splice(last + 1, 0, { role: 'note', content: NOTE_CUT, state: 'note' });
  }

  // Drops everything after the last user message (the last answer, a failed turn, notes) so it can be asked
  // again; returns false when there is no user message. Used by Regenerate and Retry.
  dropAfterLastUser() {
    for (let i = this.items.length - 1; i >= 0; i--) {
      if (this.items[i].role === 'user' && this.items[i].state !== 'cut') {
        this.items.length = i + 1;
        return true;
      }
    }
    return false;
  }

  clear() {
    this.items = [];
  }
}

// One id per turn. newChat() and Forget key invalidate it, so a turn that is still unwinding after its
// conversation was cleared can no longer touch the page or the busy state of a later turn. Pure: no DOM.
export class TurnGate {
  constructor() {
    this.current = 0;
  }

  begin() {
    this.current += 1;
    return this.current;
  }

  invalidate() {
    this.current += 1;
  }

  isLive(id) {
    return id === this.current;
  }
}
