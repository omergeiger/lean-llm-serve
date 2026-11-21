// Security invariants of markdown.mjs over seeded random hostile input (cycle 38 review, T44/T48).
// Whatever the text: only known node types come out, every link is http(s) without userinfo, a link href is
// exactly the parsed URL, and parsing stays fast. A failure prints the seed and the input.
import test from 'node:test';
import assert from 'node:assert/strict';
import { parse } from '../../src/lean_llm_serve/ui/static/markdown.mjs';

const PIECES = ['*', '**', '`', '```\n', '[', ']', '(', ')', '](', 'http://', 'https://', 'javascript:', 'JaVa\tScRiPt:', 'data:',
  '\n', '\n- ', '  - ', '1. ', '# ', ' ', 'a', '<', '>', '"', '@', 'u:p@', '‮', '⁦', '//', '\\', 'x.com/', '%0a', '<script>', '<img src=x onerror=1>'];
const BLOCKS = new Set(['paragraph', 'list', 'code']);
const INLINES = new Set(['text', 'code', 'strong', 'em', 'link']);

function rng(seed) {
  let s = seed >>> 0;
  return () => {
    s = (Math.imul(s, 1664525) + 1013904223) >>> 0;
    return s / 4294967296;
  };
}

function checkInline(n, input) {
  assert.ok(INLINES.has(n.type), `unknown inline type ${n.type} for ${JSON.stringify(input)}`);
  if (n.type === 'link') {
    const u = new URL(n.href);
    assert.ok(u.protocol === 'http:' || u.protocol === 'https:', `scheme ${n.href} for ${JSON.stringify(input)}`);
    assert.equal(u.username + u.password, '', `userinfo ${n.href} for ${JSON.stringify(input)}`);
    assert.equal(n.href, u.href);
    assert.equal(n.host, u.host);
    assert.ok(n.label.endsWith(`(${u.host})`) || n.label === n.href);
  }
  if (n.type === 'text' || n.type === 'code') assert.equal(typeof n.text, 'string');
  (n.children || []).forEach((c) => checkInline(c, input));
}

function checkBlock(b, input) {
  assert.ok(BLOCKS.has(b.type), `unknown block type ${b.type} for ${JSON.stringify(input)}`);
  assert.ok(b.dir === 'auto' || b.dir === 'ltr');
  if (b.type === 'list') {
    for (const item of b.items) {
      assert.ok(Array.isArray(item.children), `unparsed list item for ${JSON.stringify(input)}`);
      item.children.forEach((c) => checkInline(c, input));
      if (item.sub) checkBlock(item.sub, input);
    }
  } else if (b.type === 'paragraph') b.children.forEach((c) => checkInline(c, input));
}

test('random hostile input never yields an unsafe node, link or slow parse (seed 38)', () => {
  const rand = rng(38);
  let worst = 0;
  for (let r = 0; r < 4000; r++) {
    let s = '';
    const len = 1 + Math.floor(rand() * 300);
    for (let i = 0; i < len; i++) s += PIECES[Math.floor(rand() * PIECES.length)];
    const t = performance.now();
    const tree = parse(s);
    worst = Math.max(worst, performance.now() - t);
    tree.forEach((b) => checkBlock(b, s));
  }
  assert.ok(worst < 200, `worst parse ${worst} ms`);
});

test('scheme tricks stay text: case, tab, newline, leading space, protocol-relative, backslash userinfo', () => {
  for (const url of ['JaVaScRiPt:alert(1)', 'java\tscript:alert(1)', ' javascript:alert(1)', 'vbscript:x', 'file:///etc/passwd',
    '//evil.example/', 'https://good.example@evil.example/', 'https://a:b@evil.example/']) {
    const tree = parse(`[click](${url})`);
    const found = [];
    const walk = (n) => {
      if (n.type === 'link') found.push(n.href);
      (n.children || []).forEach(walk);
      (n.items || []).forEach(walk);
    };
    tree.forEach(walk);
    assert.deepEqual(found, [], url);
  }
});
