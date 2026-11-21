import test from 'node:test';
import assert from 'node:assert/strict';
import { parse, countNodes, MAX_NODES } from '../../src/lean_llm_serve/ui/static/markdown.mjs';

const T = (text) => ({ type: 'text', text });
const para = (...children) => ({ type: 'paragraph', dir: 'auto', children });

// All inline nodes of a tree, flattened.
function inlines(tree) {
  const out = [];
  const walk = (n) => {
    if (n.type === 'text' || n.type === 'code' || n.type === 'link') out.push(n);
    (n.children || []).forEach(walk);
    (n.items || []).forEach(walk);
    if (n.sub) walk(n.sub);
  };
  tree.forEach(walk);
  return out;
}
const links = (tree) => inlines(tree).filter((n) => n.type === 'link');

test('paragraphs and plain text', () => {
  assert.deepEqual(parse('one\ntwo\n\nthree'), [para(T('one\ntwo')), para(T('three'))]);
  assert.deepEqual(parse(''), []);
});

test('inline: code, bold, italic, nested', () => {
  assert.deepEqual(parse('a `b` **c** *d*'), [
    para(T('a '), { type: 'code', text: 'b' }, T(' '), { type: 'strong', children: [T('c')] }, T(' '), { type: 'em', children: [T('d')] }),
  ]);
  const nested = parse('**bold *and italic* here**')[0].children[0];
  assert.equal(nested.type, 'strong');
  assert.deepEqual(nested.children.map((n) => n.type), ['text', 'em', 'text']);
});

test('unmatched and empty markers stay text', () => {
  for (const s of ['**open', '*open', '`open', '****', '**', 'x * spaced *', 'a * b', '[open', '[a](no close']) {
    const tree = parse(s);
    assert.equal(inlines(tree).map((n) => n.text).join(''), s, s);
  }
});

test('headings render as a bold paragraph', () => {
  assert.deepEqual(parse('## Title *x*'), [para({ type: 'strong', children: [T('Title '), { type: 'em', children: [T('x')] }] })]);
  assert.deepEqual(parse('#nospace'), [para(T('#nospace'))]);
  assert.deepEqual(parse('####### seven'), [para(T('####### seven'))]);
});

test('lists: bullet, numbered, one nested level, continuation', () => {
  const [l] = parse('- a\n- b\n  - c\n  - d\n- e\n  more');
  assert.equal(l.type, 'list');
  assert.equal(l.ordered, false);
  assert.equal(l.items.length, 3);
  assert.equal(l.items[1].sub.items.length, 2);
  assert.deepEqual(l.items[2].children, [T('e\nmore')]);
  const [n] = parse('1. x\n2) y');
  assert.equal(n.ordered, true);
  assert.equal(n.items.length, 2);
  assert.equal(parse('- a\n1. b').length, 2); // a different list type starts a new list
});

test('list nesting stops at one level', () => {
  const [l] = parse('- a\n  - b\n    - c\n      - d');
  assert.equal(l.items.length, 1);
  assert.equal(l.items[0].sub.items.length, 3);
  for (const it of l.items[0].sub.items) assert.equal(it.sub, null);
});

test('emphasis nesting stops at 3', () => {
  const tree = parse('**a *b **c *d* c** b* a**');
  const depth = (n) => 1 + Math.max(0, ...(n.children || []).map(depth));
  const emph = (n) => (n.type === 'strong' || n.type === 'em' ? 1 : 0) + Math.max(0, ...(n.children || []).map(emph));
  assert.ok(emph(tree[0]) <= 3, `emphasis depth ${emph(tree[0])}`);
  assert.ok(depth(tree[0]) < 10);
});

test('fenced code, unclosed fence while streaming', () => {
  assert.deepEqual(parse('```js\nlet a = 1;\n**x**\n```\nafter'), [
    { type: 'code', dir: 'ltr', text: 'let a = 1;\n**x**' },
    para(T('after')),
  ]);
  assert.deepEqual(parse('```\npartial\ncode'), [{ type: 'code', dir: 'ltr', text: 'partial\ncode' }]);
});

test('raw HTML, script, images and tables stay text', () => {
  const html = '<script>alert(1)</script> <b>x</b> <img src=x onerror=alert(1)>';
  assert.deepEqual(parse(html), [para(T(html))]);
  const img = parse('![alt](https://a.example/p.png)');
  assert.equal(inlines(img).map((n) => n.text).join('').startsWith('!'), true);
  assert.equal(links(img).length, 1); // the bracket part is an ordinary link, never an image
  const table = '| a | b |\n|---|---|\n| 1 | 2 |';
  assert.deepEqual(parse(table), [para(T(table))]);
});

test('every block carries dir', () => {
  const tree = parse('p\n\n- a\n  - b\n\n```\nc\n```\n\n# h');
  const dirs = [];
  const walk = (n) => {
    if ('dir' in n) dirs.push(n.dir);
    (n.items || []).forEach(walk);
    if (n.sub) walk(n.sub);
  };
  tree.forEach(walk);
  assert.ok(dirs.length >= 6);
  assert.deepEqual([...new Set(dirs)].sort(), ['auto', 'ltr']);
  for (const b of tree) assert.equal(b.dir, b.type === 'code' ? 'ltr' : 'auto');
});

test('Hebrew text passes through unchanged', () => {
  const he = 'שלום **עולם**';
  assert.deepEqual(parse(he)[0].children[0], T('שלום '));
});

// ---- links (R-S-5, R-S-12) ----

test('link: href is the parsed URL, host suffix shown', () => {
  assert.equal(links(parse('[docs](https://Example.COM:8443/a b)')).filter((l) => l.text === 'docs').length, 0); // a space inside the URL is not a link
  const [k] = links(parse('[docs](https://Example.COM:8443/a?b=1#c)'));
  assert.equal(k.href, new URL('https://Example.COM:8443/a?b=1#c').href);
  assert.equal(k.href, 'https://example.com:8443/a?b=1#c');
  assert.equal(k.host, 'example.com:8443');
  assert.equal(k.label, 'docs (example.com:8443)');
});

test('link text cannot hide the real host', () => {
  const [l] = links(parse('[https://bank.example](https://evil.example/login)'));
  assert.equal(l.host, 'evil.example');
  assert.equal(l.label, 'https://bank.example (evil.example)');
});

test('bare http(s) URLs become links, trailing punctuation stays outside', () => {
  const tree = parse('see https://a.example/x, and (http://b.example/y).');
  const ls = links(tree);
  assert.deepEqual(ls.map((l) => l.href), ['https://a.example/x', 'http://b.example/y']);
  const text = inlines(tree).map((n) => (n.type === 'link' ? n.href : n.text)).join('');
  assert.equal(text, 'see https://a.example/x, and (http://b.example/y).');
});

test('userinfo URLs stay text', () => {
  for (const s of ['[x](https://user:pw@evil.example/)', '[x](https://good.example@evil.example/)', 'https://good.example@evil.example/p', '[x](https://u@h.example)']) {
    const tree = parse(s);
    assert.equal(links(tree).length, 0, s);
    assert.equal(inlines(tree).map((n) => n.text).join(''), s);
  }
});

test('IDN host shows as punycode', () => {
  const [l] = links(parse('[x](https://bücher.example/)'));
  assert.equal(l.host, 'xn--bcher-kva.example');
  assert.equal(l.href, 'https://xn--bcher-kva.example/');
});

test('javascript:, data: and other schemes stay text', () => {
  for (const s of ['[x](javascript:alert(1))', '[x](data:text/html,<script>1</script>)', '[x](JaVaScRiPt:alert(1))', '[x](vbscript:x)', '[x](file:///etc/passwd)', '[x](//evil.example/)', '[x](/relative)', '[x](ftp://a.example/)', '[x](java\nscript:alert(1))']) {
    assert.equal(links(parse(s)).length, 0, s);
  }
  assert.equal(links(parse('javascript:alert(1) data:text/html,x')).length, 0);
});

test('bidi controls are stripped from link text, URL and inline code', () => {
  const rlo = '‮';
  const [l] = links(parse(`[pa${rlo}ypal](https://exa${rlo}mple.com/p${rlo}ath)`));
  assert.equal(l.text, 'paypal');
  assert.equal(l.href, 'https://example.com/path');
  assert.ok(!/[‪-‮⁦-⁩]/.test(l.label));
  for (const cp of [0x202a, 0x202b, 0x202c, 0x202d, 0x202e, 0x2066, 0x2067, 0x2068, 0x2069]) {
    const ch = String.fromCodePoint(cp);
    const code = parse(`\`a${ch}b\``)[0].children[0];
    assert.deepEqual(code, { type: 'code', text: 'ab' });
    assert.equal(links(parse(`[t${ch}](https://a.example/${ch})`))[0].href, 'https://a.example/');
  }
});

test('over-long URLs and link texts are not links', () => {
  assert.equal(links(parse(`[x](https://a.example/${'a'.repeat(3000)})`)).length, 0);
  assert.equal(links(parse(`https://a.example/${'a'.repeat(3000)}`)).length, 0);
  assert.equal(links(parse(`[${'t'.repeat(2000)}](https://a.example/)`)).filter((l) => l.text.startsWith('t')).length, 0);
});

// ---- adversarial input: linear time and the node cap (R-S-9) ----

const hostile = {
  '50k stars': '*'.repeat(50000),
  '50k open brackets': '['.repeat(50000),
  '50k open brackets and one close': '['.repeat(50000) + ']',
  '50k link starts, one paren': '[a]('.repeat(50000) + ')',
  '1 MB on one line': 'a'.repeat(1_000_000),
  '1 MB of stars and text': '*a '.repeat(350_000),
  '1 MB of bold starts': '**a '.repeat(250_000),
  '1 MB of backticks': '`'.repeat(1_000_000),
  'unmatched backtick pairs': '`a '.repeat(300_000),
  'repeated http': 'http://'.repeat(150_000),
  'long URL': 'https://a.example/' + 'x'.repeat(1_000_000),
  'deep nested lists': '- a\n' + '  - b\n'.repeat(60_000),
  'many indent levels': Array.from({ length: 2000 }, (_, i) => ' '.repeat(i) + '- x').join('\n'),
  'many list items': '- x\n'.repeat(100_000),
  'many short lines': 'x\n'.repeat(500_000),
  'many bold pairs': '**a** '.repeat(100_000),
  'many links': '[a](https://a.example/) '.repeat(60_000),
  'many fences': '```\n'.repeat(100_000),
  'nested emphasis': '*a **b *c **d '.repeat(50_000),
};

for (const [name, input] of Object.entries(hostile)) {
  test(`adversarial: ${name} parses in under 200 ms and respects the node cap`, () => {
    const t0 = performance.now();
    const tree = parse(input);
    const ms = performance.now() - t0;
    assert.ok(ms < 200, `took ${ms.toFixed(0)} ms`);
    assert.ok(countNodes(tree) <= MAX_NODES + 4, `${countNodes(tree)} nodes`);
  });
}

test('past the node cap the rest of the turn is one text node', () => {
  const input = Array.from({ length: 30000 }, (_, i) => `p${i}`).join('\n\n');
  const tree = parse(input);
  assert.ok(tree.length < 30000);
  const last = tree.at(-1);
  assert.equal(last.children.length, 1);
  assert.equal(last.children[0].type, 'text');
  assert.ok(last.children[0].text.includes('p29999'));
  assert.ok(last.children[0].text.length > 1000);
  const small = parse('a **b** c *d* e `f`', { maxNodes: 3 });
  assert.ok(countNodes(small) <= 6);
  assert.equal(inlines(small).map((n) => n.text || (n.children ? '' : '')).join('').includes('f'), true);
});
