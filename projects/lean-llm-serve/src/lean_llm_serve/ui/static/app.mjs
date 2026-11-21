// DOM glue for the chat page (ADR-0009). The only module that touches the DOM. All nodes are built with
// createElement, textContent and setAttribute (no HTML strings, R-S-6). The key lives in api.mjs only.

import * as api from './api.mjs';
import { createParser } from './sse.mjs';
import { describeError, describeResponse, networkErrorText, noticeText } from './errors.mjs';
import { decide, MAX_HINT_S } from './retry.mjs';
import { parseLimit, trim, MAX_RECUTS } from './trim.mjs';
import { parse } from './markdown.mjs';
import { Conversation, TurnGate } from './conversation.mjs';

const $ = (id) => document.getElementById(id);
const keyPanel = $('key-panel');
const chatPanel = $('chat-panel');
const keyForm = $('key-form');
const keyInput = $('key-input');
const keySubmit = $('key-submit');
const keyError = $('key-error');
const modelLine = $('model-line');
const noticeEl = $('notice');
const thread = $('thread');
const statusEl = $('status');
const errorBox = $('error-box');
const errorEl = $('error');
const retryBtn = $('retry-btn');
const cutBtn = $('cut-btn');
const newFromErrorBtn = $('new-from-error-btn');
const composer = $('composer');
const input = $('input');
const sendBtn = $('send-btn');
const stopBtn = $('stop-btn');
const regenBtn = $('regen-btn');
const newBtn = $('new-btn');
const forgetBtn = $('forget-btn');

const RENDER_MS = 100; // re-render of the active turn at most this often (R-S-9)
const POLL_S = 5; // readiness poll while waiting for the first text (FR-43)
const READY_TEXT = {
  asleep: 'The service is asleep. Your first message wakes it; a cold start can take up to about 5 minutes.',
  waking: 'The model is starting.',
  ready: 'The service is ready.',
  draining: 'The service is shutting down.',
};

const conv = new Conversation();
const gate = new TurnGate(); // per-turn id: a stale turn must not touch a newer state
const nodes = new Map(); // conversation item -> its DOM node
let busy = false;
let abortCtl = null;
let renderTimer = null;
let waitTimer = null;
let canRetry = false; // the last turn failed after partial text; Retry resends it
let lastFailure = null; // the last non-retryable failure, for the message
let lastLimit = null; // {tokens, limit} read from the last "too long" refusal

// ---- small DOM helpers -------------------------------------------------------------------------

function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

function setStatus(text) {
  statusEl.textContent = text;
}

function nearBottom() {
  const s = document.scrollingElement;
  return s.scrollHeight - s.scrollTop - s.clientHeight < 80;
}

function scrollDown() {
  const s = document.scrollingElement;
  s.scrollTop = s.scrollHeight;
}

// ---- markdown tree -> nodes --------------------------------------------------------------------

function renderInline(children, parent) {
  for (const n of children) {
    if (n.type === 'text') {
      parent.append(document.createTextNode(n.text));
    } else if (n.type === 'code') {
      parent.append(el('code', '', n.text));
    } else if (n.type === 'strong' || n.type === 'em') {
      const node = document.createElement(n.type);
      renderInline(n.children, node);
      parent.append(node);
    } else if (n.type === 'link') {
      const a = document.createElement('a');
      a.setAttribute('href', n.href);
      a.setAttribute('target', '_blank');
      a.setAttribute('rel', 'noopener noreferrer nofollow');
      a.setAttribute('referrerpolicy', 'no-referrer');
      a.textContent = n.label;
      parent.append(a);
    }
  }
}

function renderList(list) {
  const root = document.createElement(list.ordered ? 'ol' : 'ul');
  root.setAttribute('dir', list.dir);
  for (const item of list.items) {
    const li = document.createElement('li');
    li.setAttribute('dir', item.dir);
    renderInline(item.children, li);
    if (item.sub) li.append(renderList(item.sub));
    root.append(li);
  }
  return root;
}

function renderBlocks(tree, parent) {
  for (const b of tree) {
    if (b.type === 'paragraph') {
      const p = document.createElement('p');
      p.setAttribute('dir', b.dir);
      renderInline(b.children, p);
      parent.append(p);
    } else if (b.type === 'list') {
      parent.append(renderList(b));
    } else if (b.type === 'code') {
      const pre = document.createElement('pre');
      pre.setAttribute('dir', 'ltr');
      pre.append(el('code', '', b.text));
      parent.append(pre);
    }
  }
}

// ---- conversation items -> nodes ---------------------------------------------------------------

function copyButton(item) {
  const b = el('button', 'copy', 'Copy');
  b.type = 'button';
  b.addEventListener('click', () => {
    navigator.clipboard.writeText(item.content).then(
      () => {
        b.textContent = 'Copied';
        setTimeout(() => {
          b.textContent = 'Copy';
        }, 1500);
      },
      () => {
        b.textContent = 'Copy failed';
      },
    );
  });
  return b;
}

function buildItem(item) {
  if (item.role === 'note') {
    const p = el('p', 'note-line', item.content);
    p.setAttribute('dir', 'auto');
    return p;
  }
  const box = el('div', 'msg ' + item.role + (item.state === 'cut' ? ' cut' : ''));
  const tags = { stopped: 'Stopped', failed: 'Failed', cut: 'Left out of what is sent' };
  if (tags[item.state]) box.append(el('span', 'tag', tags[item.state]));
  if (item.role === 'user') {
    const p = el('p', 'plain', item.content);
    p.setAttribute('dir', 'auto');
    box.append(p);
    return box;
  }
  renderBlocks(parse(item.content), box);
  if (item.finishReason === 'length') box.append(el('p', 'note-line', 'The answer was cut off at the length limit.'));
  if ((item.state === 'done' || item.state === 'stopped') && item.content !== '') box.append(copyButton(item));
  return box;
}

function renderThread() {
  const nodesInOrder = conv.items.map((item) => {
    if (!nodes.has(item)) nodes.set(item, buildItem(item));
    return nodes.get(item);
  });
  thread.replaceChildren(...nodesInOrder);
}

function refreshItem(item) {
  const follow = nearBottom();
  const old = nodes.get(item);
  const fresh = buildItem(item);
  nodes.set(item, fresh);
  if (old && old.parentNode === thread) old.replaceWith(fresh);
  else renderThread();
  if (follow) scrollDown();
}

function scheduleRender(item) {
  if (renderTimer !== null) return;
  renderTimer = setTimeout(() => {
    renderTimer = null;
    refreshItem(item);
  }, RENDER_MS);
}

function flushRender(item) {
  if (renderTimer !== null) {
    clearTimeout(renderTimer);
    renderTimer = null;
  }
  refreshItem(item);
}

function removeItem(item) {
  const i = conv.items.indexOf(item);
  if (i !== -1) conv.items.splice(i, 1);
  nodes.delete(item);
}

function lastUserItem() {
  for (let i = conv.items.length - 1; i >= 0; i--) if (conv.items[i].role === 'user' && conv.items[i].state !== 'cut') return conv.items[i];
  return null;
}

// ---- controls and messages ---------------------------------------------------------------------

function showError(text, { retry = false, cut = false, newChat = false } = {}) {
  errorEl.textContent = text;
  retryBtn.hidden = !retry;
  cutBtn.hidden = !cut;
  newFromErrorBtn.hidden = !newChat;
  errorBox.hidden = false;
}

function clearError() {
  errorBox.hidden = true;
  errorEl.textContent = '';
  canRetry = false;
}

function updateControls() {
  sendBtn.disabled = busy;
  stopBtn.hidden = !busy;
  const last = [...conv.items].reverse().find((m) => m.role !== 'note');
  regenBtn.hidden = busy || !(last && last.role === 'assistant' && (last.state === 'done' || last.state === 'stopped'));
  retryBtn.disabled = busy;
}

function enterChat() {
  keyPanel.hidden = true;
  chatPanel.hidden = false;
  modelLine.hidden = false;
  renderThread();
  updateControls();
  input.focus();
}

function askKey(message) {
  chatPanel.hidden = true;
  keyPanel.hidden = false;
  modelLine.hidden = true;
  keyError.textContent = message || '';
  keyError.hidden = !message;
  keyInput.focus();
}

function showService(fresh) {
  if (busy) return;
  const engine = fresh && fresh.status === 200 && fresh.body && typeof fresh.body === 'object' ? fresh.body.engine : null;
  setStatus(typeof engine === 'string' && Object.hasOwn(READY_TEXT, engine) ? READY_TEXT[engine] : '');
}

// ---- waiting, polling, countdown ---------------------------------------------------------------

function sleep(ms, signal) {
  return new Promise((resolve) => {
    if (signal.aborted) return resolve();
    const t = setTimeout(done, ms);
    function done() {
      clearTimeout(t);
      signal.removeEventListener('abort', done);
      resolve();
    }
    signal.addEventListener('abort', done);
  });
}

// "Waiting" with elapsed seconds, and a readiness poll every POLL_S seconds while no text has arrived.
function startWait(t0, signal) {
  let polling = false;
  let engine = null;
  waitTimer = setInterval(() => {
    const s = Math.floor((performance.now() - t0) / 1000);
    const warm = engine === 'waking' ? ' The model is starting.' : '';
    setStatus(`Waiting for the first words (${s} s).${warm} A cold start can take up to about 5 minutes.`);
    if (s > 0 && s % POLL_S === 0 && !polling) {
      polling = true;
      api.ready(signal).then((fresh) => {
        polling = false;
        engine = fresh && fresh.body && typeof fresh.body === 'object' ? fresh.body.engine : null;
      });
    }
  }, 1000);
  setStatus('Waiting for the first words (0 s). A cold start can take up to about 5 minutes.');
}

function stopWait() {
  if (waitTimer !== null) clearInterval(waitTimer);
  waitTimer = null;
}

// Count down the server's retry-after (or less when a poll says ready), then take a fresh readiness
// reading and apply the retry rule (R-S-3). Returns 'retry' or 'stop'.
async function waitThenDecide(hintS, retries, elapsed, signal) {
  const wait = Math.min(Number.isFinite(hintS) && hintS > 0 ? hintS : POLL_S, MAX_HINT_S);
  for (let left = Math.ceil(wait); left > 0 && !signal.aborted; left--) {
    setStatus(`The model is starting. Trying again in ${left} s. Press Stop to cancel.`);
    if (left % POLL_S === 0 && left !== Math.ceil(wait)) {
      const poll = await api.ready(signal);
      if (poll && poll.status === 200 && poll.body && poll.body.engine === 'ready') break;
    }
    await sleep(1000, signal);
  }
  if (signal.aborted) return 'stop';
  const fresh = await api.ready(signal);
  return decide({ fresh, retries, elapsedS: elapsed(), retryAfterS: hintS, stopped: signal.aborted });
}

// ---- one request ---------------------------------------------------------------------------------

async function attempt(item, signal, live) {
  let response;
  try {
    response = await api.chatStream(conv.messages(), signal);
  } catch {
    return { kind: signal.aborted ? 'stopped' : 'network' };
  }
  if (!response.ok) {
    const body = await api.readJson(response);
    const serverMessage = body && body.error && typeof body.error.message === 'string' ? body.error.message : '';
    return { kind: 'http', d: describeResponse(response.status, body), status: response.status, serverMessage };
  }
  if (!response.body) return { kind: 'broken' };
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  const parser = createParser();
  let finish = null;
  let sawDone = false;
  try {
    while (!sawDone) {
      const { done, value } = await reader.read();
      if (!live()) return { kind: 'stopped' }; // the conversation was cleared: drop late events
      if (done) break;
      for (const ev of parser.feed(decoder.decode(value, { stream: true }))) {
        if (ev.type === 'delta') {
          if (item.content === '') stopWait();
          item.content += ev.text;
          scheduleRender(item);
        } else if (ev.type === 'finish') {
          finish = ev.reason;
        } else if (ev.type === 'error') {
          return { kind: 'frame', d: describeError(ev.error) };
        } else if (ev.type === 'done') {
          sawDone = true;
        }
      }
    }
  } catch {
    return { kind: signal.aborted ? 'stopped' : 'broken' };
  } finally {
    reader.cancel().catch(() => {});
  }
  return sawDone ? { kind: 'done', finish } : { kind: 'broken' };
}

// ---- one turn (with the automatic retry and the "too long" handling) -----------------------------

// Drops the user's last message from the thread and puts it back in the input (FR-42: it stays in the input).
function restoreInput() {
  const u = lastUserItem();
  if (!u) return;
  removeItem(u);
  if (input.value === '') input.value = u.content;
}

function applyCut() {
  const t = trim(conv.messages(), lastLimit);
  if (t.dropped === 0) return false;
  conv.cutOldest(t.dropped);
  nodes.clear();
  renderThread();
  return true;
}

async function runTurn(cutMode) {
  const turnId = gate.begin();
  const live = () => gate.isLive(turnId);
  busy = true;
  clearError();
  updateControls();
  const ctl = new AbortController();
  abortCtl = ctl;
  const item = conv.startAssistant();
  renderThread();
  scrollDown();
  const t0 = performance.now();
  const elapsed = () => (performance.now() - t0) / 1000;
  startWait(t0, ctl.signal);
  let retries = 0;
  let recuts = 0;
  let outcome = 'failed';
  try {
    for (;;) {
      const r = await attempt(item, ctl.signal, live);
      if (r.kind === 'done') {
        conv.finish(item, 'done', r.finish);
        outcome = 'done';
        break;
      }
      if (r.kind === 'stopped' || ctl.signal.aborted) {
        outcome = 'stopped';
        break;
      }
      if (r.kind === 'http' && r.d.code === 'unauthenticated') {
        outcome = 'auth';
        break;
      }
      if (r.kind === 'http' && r.d.code === 'request_too_large' && r.d.param === 'messages') {
        lastLimit = parseLimit(r.serverMessage);
        if (!cutMode) {
          outcome = 'toolong';
          break;
        }
        if (recuts < MAX_RECUTS && conv.messages().length > 1 && applyCut()) {
          recuts++;
          continue; // refused at the size check: costs nothing, wakes nothing
        }
        outcome = conv.messages().length > 1 ? 'toolong-still' : 'alone';
        break;
      }
      const warming = (r.kind === 'http' && r.d.code === 'model_warming') || (r.kind === 'network' && item.content === '');
      if (warming) {
        const hint = r.kind === 'http' ? r.d.retryAfterS : null;
        stopWait(); // the countdown owns the status line now
        const verdict = await waitThenDecide(hint, retries, elapsed, ctl.signal);
        if (ctl.signal.aborted) {
          outcome = 'stopped';
          break;
        }
        if (verdict === 'retry') {
          retries++;
          startWait(t0, ctl.signal);
          continue;
        }
        outcome = 'warming-stop';
        break;
      }
      outcome = 'failed';
      lastFailure = r;
      break;
    }
  } finally {
    if (live()) {
      stopWait();
      abortCtl = null;
    }
  }
  if (!live()) return; // newChat or Forget key ran meanwhile: it already reset the page
  finishTurn(item, outcome);
  busy = false;
  updateControls();
  if (outcome === 'done' || outcome === 'stopped') {
    const fresh = await api.ready();
    if (live()) showService(fresh);
  }
}


function finishTurn(item, outcome) {
  const hadText = item.content !== '';
  if (outcome === 'done') {
    setStatus('Done.');
    if (!hadText) removeItem(item);
  } else if (outcome === 'stopped') {
    setStatus('Stopped.');
    if (hadText) {
      conv.finish(item, 'stopped');
    } else {
      removeItem(item);
      restoreInput();
    }
  } else if (outcome === 'toolong' || outcome === 'toolong-still') {
    removeItem(item);
    setStatus('');
    showError(describeError({ code: 'request_too_large' }).text, { cut: outcome === 'toolong', newChat: true });
  } else if (outcome === 'alone') {
    removeItem(item);
    restoreInput();
    setStatus('');
    showError('Your message alone is too long; shorten it.');
  } else if (outcome === 'auth') {
    removeItem(item);
    restoreInput();
    api.forget();
    setStatus('');
    askKey(describeError({ code: 'unauthenticated' }).text);
  } else {
    const text = outcome === 'warming-stop'
      ? 'The model is still starting or the service is not ready. Press Send to try again.'
      : lastFailure && lastFailure.kind === 'http' ? lastFailure.d.text
      : lastFailure && lastFailure.kind === 'frame' ? lastFailure.d.text
      : lastFailure && lastFailure.kind === 'network' ? networkErrorText()
      : 'The answer ended early.';
    setStatus('');
    if (hadText) {
      conv.finish(item, 'failed');
      canRetry = true;
      showError(text, { retry: true });
    } else {
      removeItem(item);
      restoreInput();
      showError(text);
    }
  }
  lastFailure = null;
  renderThread();
  if (item && nodes.has(item)) flushRender(item);
}

// ---- actions -------------------------------------------------------------------------------------

function send() {
  const text = input.value;
  if (busy || text.trim() === '') return;
  conv.addUser(text);
  input.value = '';
  renderThread();
  runTurn(false);
}

function resendLast(cutMode) {
  if (busy || !conv.dropAfterLastUser()) return;
  nodes.clear();
  renderThread();
  runTurn(cutMode);
}

function newChat() {
  gate.invalidate();
  if (abortCtl) abortCtl.abort();
  abortCtl = null;
  stopWait();
  if (renderTimer !== null) clearTimeout(renderTimer);
  renderTimer = null;
  conv.clear();
  nodes.clear();
  thread.replaceChildren();
  clearError();
  setStatus('');
  busy = false;
  updateControls();
  input.focus();
}

function forgetKey() {
  newChat();
  api.forget();
  input.value = '';
  keyInput.value = '';
  noticeEl.textContent = '';
  askKey('');
}

async function onKeySubmit(event) {
  event.preventDefault();
  const value = keyInput.value;
  if (value === '') return;
  keySubmit.disabled = true;
  keyError.hidden = true;
  api.setCredential(value);
  let result = null;
  try {
    result = await api.models();
  } catch {
    api.forget();
    askKey(networkErrorText());
    keySubmit.disabled = false;
    return;
  }
  keySubmit.disabled = false;
  if (result.status === 200 && api.currentModel()) {
    keyInput.value = '';
    modelLine.textContent = `Model: ${api.currentModel()}`;
    noticeEl.textContent = noticeText(result.tier, document.documentElement.dataset.p0Days);
    enterChat();
    showService(await api.ready());
  } else {
    api.forget();
    askKey(describeResponse(result.status, result.body).text);
  }
}

// ---- wiring --------------------------------------------------------------------------------------

keyForm.addEventListener('submit', onKeySubmit);
composer.addEventListener('submit', (e) => {
  e.preventDefault();
  send();
});
input.addEventListener('keydown', (e) => {
  const touch = window.matchMedia('(pointer: coarse)').matches;
  if (e.key === 'Enter' && !e.shiftKey && !e.isComposing && !touch) {
    e.preventDefault();
    send();
  }
});
stopBtn.addEventListener('click', () => {
  if (abortCtl) abortCtl.abort();
});
regenBtn.addEventListener('click', () => resendLast(false));
retryBtn.addEventListener('click', () => resendLast(false));
newBtn.addEventListener('click', newChat);
newFromErrorBtn.addEventListener('click', newChat);
forgetBtn.addEventListener('click', forgetKey);
cutBtn.addEventListener('click', () => {
  if (busy) return;
  if (!applyCut()) {
    restoreInput();
    showError('Your message alone is too long; shorten it.');
    return;
  }
  resendLast(true);
});

// Back/forward cache (R-S-13): drop the key when the page is hidden for navigation; ask again on return.
window.addEventListener('pagehide', () => {
  if (abortCtl) abortCtl.abort();
  api.forget();
});
window.addEventListener('pageshow', () => {
  if (!api.hasCredential() && keyPanel.hidden) askKey('Enter your key again.');
});
window.addEventListener('beforeunload', (e) => {
  if (!conv.isEmpty) {
    e.preventDefault();
    e.returnValue = '';
  }
});

$('origin-line').textContent = `This page is at ${location.origin}. Enter your key only if this address is the one you were given.`;
