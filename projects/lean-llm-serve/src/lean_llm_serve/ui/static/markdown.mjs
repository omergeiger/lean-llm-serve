// Safe markdown subset (FR-44): text in, a plain object tree out. No HTML strings, no DOM.
//
// Blocks: paragraph, list {ordered, items[{children, sub}]} (one nesting level), code, headings as a bold
// paragraph. Inline: text, code, strong, em, link. Everything else (raw HTML, images, tables) stays text.
// Every block carries `dir` ('auto', or 'ltr' for code) for the renderer.
// The scanner is linear: no backtracking regex on user text, searches that fail are remembered, every
// token is length-capped. Emphasis nests 3 deep, lists 1 deep, a turn has at most MAX_NODES nodes and the
// rest is one text node (R-S-9). Bidi controls are stripped from link text, URLs and inline code (R-S-5,
// R-S-12). Links are http: or https: only, no userinfo; href comes from the parsed URL (R-S-5).

export const MAX_NODES = 20000;
const MAX_EMPHASIS_DEPTH = 3;
const MAX_URL = 2048;
const MAX_LINK_TEXT = 1000;

const BIDI = /[‪-‮⁦-⁩]/g;
const UNSAFE_URL_CHAR = /[\s\u0000-\u001f\u007f]/;

export function stripBidi(s) {
  return s.replace(BIDI, '');
}

// A usable http(s) URL without userinfo, or null.
function safeUrl(raw) {
  if (raw.length === 0 || raw.length > MAX_URL || UNSAFE_URL_CHAR.test(raw)) return null;
  let url;
  try {
    url = new URL(raw);
  } catch {
    return null;
  }
  if (url.protocol !== 'http:' && url.protocol !== 'https:') return null;
  if (url.username !== '' || url.password !== '') return null;
  return url;
}

function isWordChar(code) {
  return (code >= 48 && code <= 57) || (code >= 65 && code <= 90) || (code >= 97 && code <= 122) || code === 95;
}

function isSpace(code) {
  return code === 32 || code === 9 || code === 10 || code === 13 || code === 12 || code === 11;
}

function parseInline(s, depth, ctx) {
  const out = [];
  const n = s.length;
  let i = 0;
  let textStart = 0;
  // Failed searches are remembered: if nothing matches after one position, nothing matches after later ones.
  let noBacktick = false;
  let noDouble = false;
  let noSingle = false;
  let noClose = false;
  let noParen = false;
  let closeIdx = -1;
  let parenIdx = -1;

  const emit = (node) => {
    ctx.count++;
    out.push(node);
  };
  const flush = (end) => {
    if (end > textStart) emit({ type: 'text', text: s.slice(textStart, end) });
  };

  while (i < n) {
    if (ctx.count >= ctx.cap) {
      out.push({ type: 'text', text: s.slice(textStart) }); // the rest as one text node
      return out;
    }
    const c = s.charCodeAt(i);

    if (c === 96 && !noBacktick) {
      const j = s.indexOf('`', i + 1);
      if (j === -1) noBacktick = true;
      else if (j > i + 1) {
        flush(i);
        emit({ type: 'code', text: stripBidi(s.slice(i + 1, j)) });
        i = textStart = j + 1;
        continue;
      }
    } else if (c === 42 && depth < MAX_EMPHASIS_DEPTH) {
      if (s.charCodeAt(i + 1) === 42) {
        if (!noDouble) {
          const j = s.indexOf('**', i + 2);
          if (j === -1) noDouble = true;
          else if (j > i + 2) {
            flush(i);
            const children = parseInline(s.slice(i + 2, j), depth + 1, ctx);
            emit({ type: 'strong', children });
            i = textStart = j + 2;
            continue;
          }
        }
      } else if (!noSingle && i + 1 < n && !isSpace(s.charCodeAt(i + 1))) {
        let k = i + 1;
        let found = -1;
        for (;;) {
          k = s.indexOf('*', k);
          if (k === -1) {
            noSingle = true;
            break;
          }
          if (s.charCodeAt(k + 1) === 42) k += 2; // part of a ** pair
          else if (k === i + 1 || isSpace(s.charCodeAt(k - 1))) k += 1;
          else {
            found = k;
            break;
          }
        }
        if (found !== -1) {
          flush(i);
          const children = parseInline(s.slice(i + 1, found), depth + 1, ctx);
          emit({ type: 'em', children });
          i = textStart = found + 1;
          continue;
        }
      }
    } else if (c === 91 && !noClose) {
      if (closeIdx <= i) closeIdx = s.indexOf(']', i + 1);
      if (closeIdx === -1) noClose = true;
      else if (closeIdx - i <= MAX_LINK_TEXT && s.charCodeAt(closeIdx + 1) === 40 && !noParen) {
        const nextOpen = s.indexOf('[', i + 1);
        if (nextOpen === -1 || nextOpen > closeIdx) {
          const start = closeIdx + 2;
          if (parenIdx < start) parenIdx = s.indexOf(')', start);
          if (parenIdx === -1) noParen = true;
          else {
            const url = safeUrl(stripBidi(s.slice(start, parenIdx)));
            if (url) {
              flush(i);
              const text = stripBidi(s.slice(i + 1, closeIdx)) || url.href;
              emit({ type: 'link', href: url.href, host: url.host, text, label: `${text} (${url.host})` });
              i = textStart = parenIdx + 1;
              continue;
            }
          }
        }
      }
    } else if (c === 104 && (s.startsWith('http://', i) || s.startsWith('https://', i)) && (i === 0 || !isWordChar(s.charCodeAt(i - 1)))) {
      let j = i;
      const limit = Math.min(n, i + MAX_URL + 1);
      while (j < limit) {
        const d = s.charCodeAt(j);
        if (isSpace(d) || d === 60 || d === 62 || d === 34) break; // whitespace, < > "
        j++;
      }
      if (j - i > MAX_URL) {
        i = j; // too long to be a link: skip the whole run as text
        continue;
      }
      let end = j;
      while (end > i && '.,;:!?)]}\'"*'.includes(s[end - 1])) end--;
      const url = safeUrl(stripBidi(s.slice(i, end)));
      if (url) {
        flush(i);
        emit({ type: 'link', href: url.href, host: url.host, text: url.href, label: url.href });
        i = textStart = end;
      } else {
        i = j;
      }
      continue;
    }
    i++;
  }
  flush(n);
  return out;
}

function leadingSpaces(line) {
  let k = 0;
  while (k < line.length && line.charCodeAt(k) === 32) k++;
  return k;
}

// A list line: {indent, ordered, text} or null. Markers: "- ", "* ", "+ ", "1. ", "1) ".
function listItem(line) {
  const indent = leadingSpaces(line);
  let k = indent;
  const c = line[k];
  let ordered = false;
  if (c === '-' || c === '*' || c === '+') k++;
  else {
    const digitsStart = k;
    while (k < line.length && k - digitsStart < 9 && line.charCodeAt(k) >= 48 && line.charCodeAt(k) <= 57) k++;
    if (k === digitsStart || (line[k] !== '.' && line[k] !== ')')) return null;
    k++;
    ordered = true;
  }
  if (line[k] !== ' ') return null;
  return { indent, ordered, text: line.slice(k + 1).trim() };
}

function fenceLine(line) {
  const k = leadingSpaces(line);
  return k <= 3 && line.startsWith('```', k);
}

function headingText(line) {
  let k = 0;
  while (k < line.length && k < 7 && line[k] === '#') k++;
  if (k === 0 || k > 6 || line[k] !== ' ') return null;
  return line.slice(k + 1).trim();
}

export function parse(text, { maxNodes = MAX_NODES } = {}) {
  const ctx = { count: 0, cap: maxNodes };
  const lines = String(text).split('\n');
  const blocks = [];
  let i = 0;

  const para = (children) => {
    ctx.count++;
    blocks.push({ type: 'paragraph', dir: 'auto', children });
  };
  const rest = (from) => {
    // Node cap reached: the remaining lines become one text node.
    blocks.push({ type: 'paragraph', dir: 'auto', children: [{ type: 'text', text: lines.slice(from).join('\n') }] });
  };

  while (i < lines.length) {
    if (ctx.count >= ctx.cap) {
      rest(i);
      break;
    }
    const line = lines[i].endsWith('\r') ? lines[i].slice(0, -1) : lines[i];
    if (line.trim() === '') {
      i++;
    } else if (fenceLine(line)) {
      const body = [];
      i++;
      while (i < lines.length && !fenceLine(lines[i])) body.push(lines[i++]);
      i++; // the closing fence; an unclosed fence runs to the end (also while streaming)
      ctx.count++;
      blocks.push({ type: 'code', dir: 'ltr', text: body.join('\n') });
    } else if (headingText(line) !== null) {
      const children = parseInline(headingText(line), 0, ctx);
      ctx.count++;
      blocks.push({ type: 'paragraph', dir: 'auto', children: [{ type: 'strong', children }] });
      i++;
    } else if (listItem(line)) {
      // A list: top-level items, one nested level, lazy continuation lines.
      let top = null;
      let target = null;
      let sub = null;
      // An item's inline content is parsed when the item is complete, so the node cap sees every node.
      const close = () => {
        if (target) {
          target.children = parseInline(target.text, 0, ctx);
          delete target.text;
        }
      };
      while (i < lines.length && ctx.count < ctx.cap) {
        const l = lines[i].endsWith('\r') ? lines[i].slice(0, -1) : lines[i];
        const li = listItem(l);
        if (li) {
          const nested = li.indent >= 2 && top !== null;
          if (!nested && top !== null && li.ordered !== top.ordered) break; // a different list starts
          close();
          if (!nested) {
            if (top === null) {
              top = { type: 'list', dir: 'auto', ordered: li.ordered, items: [] };
              ctx.count++;
            }
            target = { dir: 'auto', children: null, text: li.text, sub: null };
            top.items.push(target);
            sub = null;
          } else {
            const parent = top.items[top.items.length - 1];
            if (sub === null || sub.ordered !== li.ordered) {
              sub = { type: 'list', dir: 'auto', ordered: li.ordered, items: [] };
              ctx.count++;
              parent.sub = sub;
            }
            target = { dir: 'auto', children: null, text: li.text, sub: null };
            sub.items.push(target);
          }
          ctx.count++;
        } else if (l.trim() === '' || fenceLine(l) || headingText(l) !== null) {
          break;
        } else {
          target.text += '\n' + l.trim(); // continuation of the last item
        }
        i++;
      }
      close();
      const list = top;
      blocks.push(list);
    } else {
      const buf = [line];
      i++;
      while (i < lines.length) {
        const l = lines[i].endsWith('\r') ? lines[i].slice(0, -1) : lines[i];
        if (l.trim() === '' || fenceLine(l) || headingText(l) !== null || listItem(l)) break;
        buf.push(l);
        i++;
      }
      para(parseInline(buf.join('\n'), 0, ctx));
    }
  }
  return blocks;
}

// Number of nodes in a tree (blocks, list items and inline nodes); used by tests of the node cap.
export function countNodes(tree) {
  let n = 0;
  const walk = (node) => {
    n++;
    if (Array.isArray(node.children)) node.children.forEach(walk);
    if (Array.isArray(node.items)) node.items.forEach(walk);
    if (node.sub) walk(node.sub);
  };
  tree.forEach(walk);
  return n;
}
