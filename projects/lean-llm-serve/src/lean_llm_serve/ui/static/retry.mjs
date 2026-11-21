// The automatic-retry rule (FR-43, R-S-3). Pure function; the caller fetches /readyz right before each
// automatic retry and passes the result as `fresh`.

export const MAX_RETRIES = 5;
export const COLD_START_LIMIT_S = 300; // NFR-6
export const MAX_HINT_S = 600; // a hostile or buggy retry-after hint cannot widen the time window beyond this

// fresh: {status, body} from the fetch made immediately before this retry (body is the parsed JSON, or
//        null when unparseable), or null/undefined when the fetch itself failed.
// Returns 'retry' or 'stop'. Fails closed: anything unexpected stops.
export function decide({ fresh, retries, elapsedS, retryAfterS, stopped }) {
  if (stopped) return 'stop';
  if (!Number.isFinite(retries) || retries >= MAX_RETRIES) return 'stop';
  const hint = Number.isFinite(retryAfterS) && retryAfterS > 0 ? Math.min(retryAfterS, MAX_HINT_S) : 0;
  if (!Number.isFinite(elapsedS) || elapsedS > COLD_START_LIMIT_S + hint) return 'stop';
  if (!fresh || fresh.status !== 200) return 'stop';
  const body = fresh.body;
  if (body === null || typeof body !== 'object' || Array.isArray(body)) return 'stop';
  return body.engine === 'waking' || body.engine === 'ready' ? 'retry' : 'stop';
}
