import test from 'node:test';
import assert from 'node:assert/strict';
import * as api from '../../src/lean_llm_serve/ui/static/api.mjs';

function stubFetch() {
  const calls = [];
  globalThis.fetch = async (path, init) => {
    calls.push({ path, init });
    return new Response(JSON.stringify({ data: [{ id: 'm' }] }), { status: 200, headers: { 'x-lls-tier': 'P0' } });
  };
  return calls;
}

test('no request is made, and no Bearer null is built, without a key', async () => {
  const calls = stubFetch();
  api.forget();
  await assert.rejects(api.models());
  assert.throws(() => api.chatStream([{ role: 'user', content: 'x' }]));
  api.setCredential('');
  await assert.rejects(api.models());
  api.setCredential(null);
  assert.throws(() => api.chatStream([]));
  assert.equal(calls.length, 0);
});

test('after forget the key is gone and requests are refused again', async () => {
  const calls = stubFetch();
  api.setCredential('k-test');
  const r = await api.models();
  assert.equal(r.status, 200);
  assert.equal(calls[0].init.headers.Authorization, 'Bearer k-test');
  assert.equal(calls[0].init.redirect, 'error');
  assert.equal(calls[0].init.credentials, 'omit');
  api.forget();
  await assert.rejects(api.models());
  assert.equal(calls.length, 1);
});

test('readiness is fetched without any Authorization header', async () => {
  const calls = stubFetch();
  api.forget();
  await api.ready();
  assert.equal(calls.length, 1);
  assert.equal(calls[0].init.headers, undefined);
});
