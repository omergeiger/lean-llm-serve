// Incremental server-sent-events parser for the chat stream. Pure: no DOM, no network.
// feed(text) takes decoded text in arbitrary pieces and returns the events completed so far:
//   {type: 'delta', text}   a piece of the answer
//   {type: 'finish', reason} finish_reason from the server ('stop', 'length', ...)
//   {type: 'usage', usage}  the optional usage chunk
//   {type: 'error', error}  an in-stream error frame (the FR-8 error object)
//   {type: 'done'}          the [DONE] marker
//   {type: 'malformed'}     a data frame that is not valid JSON
// An event still incomplete when the stream ends is dropped, as the SSE format says.

export function createParser() {
  let buf = '';
  let data = [];

  function dispatch(out) {
    if (data.length === 0) return;
    const payload = data.join('\n');
    data = [];
    if (payload === '[DONE]') {
      out.push({ type: 'done' });
      return;
    }
    let obj;
    try {
      obj = JSON.parse(payload);
    } catch {
      out.push({ type: 'malformed' });
      return;
    }
    if (obj === null || typeof obj !== 'object' || Array.isArray(obj)) {
      out.push({ type: 'malformed' });
      return;
    }
    if (obj.error !== undefined && obj.error !== null) {
      out.push({ type: 'error', error: obj.error });
      return;
    }
    const choice = Array.isArray(obj.choices) ? obj.choices[0] : undefined;
    if (choice && typeof choice === 'object') {
      const content = choice.delta && choice.delta.content;
      if (typeof content === 'string' && content !== '') out.push({ type: 'delta', text: content });
      if (typeof choice.finish_reason === 'string') out.push({ type: 'finish', reason: choice.finish_reason });
    }
    if (obj.usage && typeof obj.usage === 'object') out.push({ type: 'usage', usage: obj.usage });
  }

  function feed(chunk) {
    buf += chunk;
    const out = [];
    let hold = '';
    if (buf.endsWith('\r')) {
      hold = '\r'; // a CR may be the first half of a CRLF split across chunks
      buf = buf.slice(0, -1);
    }
    const lines = buf.split(/\r\n|\n|\r/);
    buf = lines.pop() + hold; // the last piece has no line end yet
    for (const line of lines) {
      if (line === '') {
        dispatch(out);
      } else if (line.startsWith(':')) {
        // comment line (keep-alive): ignored
      } else {
        const colon = line.indexOf(':');
        const field = colon === -1 ? line : line.slice(0, colon);
        if (field === 'data') {
          let value = colon === -1 ? '' : line.slice(colon + 1);
          if (value.startsWith(' ')) value = value.slice(1);
          data.push(value);
        }
      }
    }
    return out;
  }

  return { feed };
}
