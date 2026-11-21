// Plain-language messages for the FR-8 error codes (FR-42), and the tier and data notice (FR-46).
// Pure: no DOM. Visible text never includes raw error objects, response headers or server message text.

// One entry per FR-8 code. `retry` says how the retry hint is worded: 'after' (a duration), 'midnight'
// (day-scoped limits) or none.
const CODES = {
  unauthenticated: { text: 'Your key was not accepted. Enter it again.' },
  forbidden: { text: 'This key is not allowed to do that.' },
  invalid_request: { text: 'The service could not accept this request.' },
  unsupported_feature: { text: 'This request uses something the service does not support.' },
  request_too_large: { text: 'This conversation is too long. Start a new chat.' },
  not_found: { text: 'The service does not have that address.' },
  quota_exceeded: { text: 'You have used your quota for today.', retry: 'midnight' },
  rate_limit_exceeded: { text: 'Too many requests too quickly.', retry: 'after' },
  queue_full: { text: 'The service is busy and its queue is full.', retry: 'after' },
  queue_wait_timeout: { text: 'Your request waited too long in the queue.', retry: 'after' },
  model_warming: { text: 'The model is starting.', retry: 'after' },
  generation_timeout: { text: 'The answer took too long and was stopped.' },
  structured_output_failed: { text: 'The model could not produce a valid structured answer.' },
  budget_cap_reached: { text: 'The service has reached its spending limit for now.', retry: 'after' },
  internal_error: { text: 'The service had an internal error.' },
};

export const ERROR_CODES = Object.keys(CODES);

export function formatWait(seconds) {
  const s = Math.max(1, Math.ceil(seconds));
  if (s < 60) return `in about ${s} second${s === 1 ? '' : 's'}`;
  if (s < 3600) {
    const m = Math.ceil(s / 60);
    return `in about ${m} minute${m === 1 ? '' : 's'}`;
  }
  const h = Math.ceil(s / 3600);
  return `in about ${h} hour${h === 1 ? '' : 's'}`;
}

// Message for a code, with the retry wording when the server gave a retry-after.
export function messageFor(code, retryAfterS) {
  const entry = Object.hasOwn(CODES, code) ? CODES[code] : null;
  if (!entry) return 'The service returned an error.';
  if (!entry.retry || !Number.isFinite(retryAfterS)) return entry.text;
  const when = entry.retry === 'midnight' ? 'after midnight UTC' : formatWait(retryAfterS);
  return `${entry.text} Try again ${when}.`;
}

// An error object from a JSON body or an in-stream frame: {code, message, param, retry_after_s}.
// Returns {code, text, retryAfterS, param}; code is null for a shape this page does not know.
export function describeError(err) {
  const known = err && typeof err === 'object' && typeof err.code === 'string' && Object.hasOwn(CODES, err.code);
  const code = known ? err.code : null;
  const retryAfterS = known && Number.isFinite(err.retry_after_s) ? err.retry_after_s : null;
  const param = known && typeof err.param === 'string' ? err.param : null;
  return { code, text: messageFor(code, retryAfterS), retryAfterS, param };
}

// A failed HTTP response: status and the parsed JSON body (null when the body was not JSON).
export function describeResponse(status, body) {
  if (body && typeof body === 'object' && body.error) {
    const d = describeError(body.error);
    if (d.code) return d;
  }
  return { code: null, text: `The service returned an unexpected response (HTTP ${Number(status) || 0}).`, retryAfterS: null, param: null };
}

export function networkErrorText() {
  return 'Could not reach the service. Check your connection and try again.';
}

// ---- tier and data notice (R-S-1, R-S-2) -------------------------------------------------------

const TAIL = 'Prompts are processed by a third-party GPU provider. This conversation is lost when you reload or close the page.';
const DEFAULT_RETENTION_DAYS = 30;

// The configured P0 content days: a whole number 0 to 3650, else null.
export function parseDays(raw) {
  if (typeof raw !== 'string' && typeof raw !== 'number') return null;
  const s = String(raw);
  if (!/^(0|[1-9][0-9]{0,3})$/.test(s)) return null;
  const n = Number(s);
  return n <= 3650 ? n : null;
}

function p0Text(raw) {
  const n = parseDays(raw);
  if (n === 0) return `Admin key. Your messages and answers are not stored by the service. ${TAIL}`;
  const period =
    n === null
      ? `the operator's retention period (${DEFAULT_RETENTION_DAYS} days by default)`
      : `${n} day${n === 1 ? '' : 's'}`;
  return (
    `Admin key. Your messages and answers are stored by the service. Answers the service finished are stored for ${period}, ` +
    `even if the connection dropped, and an automatic retry may store a second copy. ${TAIL}`
  );
}

const P1_TEXT = `Invited key. Your messages and answers are not stored by the service. ${TAIL}`;

// tier: the x-lls-tier header value ('P0', 'P1', or anything else/missing); p0DaysRaw: the data-p0-days value.
export function noticeText(tier, p0DaysRaw) {
  if (tier === 'P0') return p0Text(p0DaysRaw);
  if (tier === 'P1') return P1_TEXT;
  return `${p0Text(p0DaysRaw)} ${P1_TEXT}`;
}
