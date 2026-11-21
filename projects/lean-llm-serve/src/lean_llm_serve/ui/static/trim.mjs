// "Continue with recent turns only" (FR-42): keep the newest whole user/assistant pairs and always the
// last user message. Pure: works on [{role, content}] and returns what to send.

export const MAX_RECUTS = 3;
const SAFETY = 0.9;

// Reads "input is N tokens; the P1 input limit is M" (the M1 FR-7 message, pinned by a contract test).
export function parseLimit(message) {
  if (typeof message !== 'string') return null;
  const m = /input is ([0-9]{1,9}) tokens; the P[01] input limit is ([0-9]{1,9})/.exec(message);
  if (!m) return null;
  const tokens = Number(m[1]);
  const limit = Number(m[2]);
  return tokens > 0 && limit > 0 ? { tokens, limit } : null;
}

// info: {tokens, limit} from parseLimit, or null (then half of the text is kept).
// Returns {messages, dropped, onlyLast}: the messages to send, how many oldest messages were left out, and
// whether only the last message remains.
export function trim(messages, info) {
  let lastUser = -1;
  for (let i = messages.length - 1; i >= 0; i--) {
    if (messages[i].role === 'user') {
      lastUser = i;
      break;
    }
  }
  if (lastUser === -1) return { messages: messages.slice(), dropped: 0, onlyLast: false };
  const len = (m) => m.content.length;
  const total = messages.reduce((n, m) => n + len(m), 0);
  const ratio = info && info.tokens > info.limit ? info.limit / info.tokens : 0.5;
  const budget = Math.floor(total * ratio * SAFETY);
  let start = lastUser;
  let used = len(messages[lastUser]);
  for (let tail = lastUser + 1; tail < messages.length; tail++) used += len(messages[tail]);
  while (start > 0) {
    const pair = start >= 2 && messages[start - 1].role === 'assistant' && messages[start - 2].role === 'user';
    const unit = pair ? 2 : 1;
    let add = 0;
    for (let i = start - unit; i < start; i++) add += len(messages[i]);
    if (used + add > budget) break;
    used += add;
    start -= unit;
  }
  const kept = messages.slice(start);
  return { messages: kept, dropped: start, onlyLast: kept.length === 1 };
}
