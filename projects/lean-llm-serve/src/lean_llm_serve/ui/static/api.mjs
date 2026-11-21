// The only module that talks to the network, and the only one that holds the key (page memory only, FR-36).
// Every request goes through call(), which sets the four fixed fetch options (R-S-7).

let credential = null; // never stored, logged, shown or put in a URL; dropped by forget()
let modelId = null;

export function setCredential(value) {
  credential = value;
}

export function hasCredential() {
  return credential !== null;
}

export function forget() {
  credential = null;
  modelId = null;
}

export function currentModel() {
  return modelId;
}

function call(path, init) {
  return fetch(path, { ...init, redirect: 'error', credentials: 'omit', cache: 'no-store', referrerPolicy: 'no-referrer' });
}

function authHeaders(extra) {
  if (typeof credential !== 'string' || credential === '') throw new Error('no key'); // never send "Bearer null"
  return { ...extra, Authorization: 'Bearer ' + credential };
}

export async function readJson(response) {
  try {
    return await response.json();
  } catch {
    return null; // not JSON: the caller shows a generic message
  }
}

// GET /v1/models. Returns {status, body, tier}; throws on a network error. Remembers the model id on 200.
export async function models(signal) {
  const response = await call('/v1/models', { method: 'GET', headers: authHeaders({}), signal });
  const body = await readJson(response);
  if (response.status === 200 && body && Array.isArray(body.data) && body.data[0] && typeof body.data[0].id === 'string') {
    modelId = body.data[0].id;
  }
  return { status: response.status, body, tier: response.headers.get('x-lls-tier') };
}

// GET /readyz (no key). Returns {status, body} with body null when unparseable; null when the fetch failed.
export async function ready(signal) {
  try {
    const response = await call('/readyz', { method: 'GET', signal });
    return { status: response.status, body: await readJson(response) };
  } catch {
    return null;
  }
}

// POST /v1/chat/completions with stream: true. No max_tokens, sampling, tool or session fields (FR-37).
// Returns the fetch Response; throws on a network error or abort.
export function chatStream(messages, signal) {
  const body = JSON.stringify({ model: modelId, messages, stream: true });
  return call('/v1/chat/completions', {
    method: 'POST',
    headers: authHeaders({ 'Content-Type': 'application/json' }),
    body,
    signal,
  });
}
