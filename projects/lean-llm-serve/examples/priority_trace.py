"""Priority demo against a local gateway in test mode: three invited (P1) requests, then one admin (P0) request.

Start the server with a slow mock engine and two slots, invited users capped at one:

    MOCK_TOKENS_PER_S=8 ENGINE_SLOTS=2 P1_MAX_SLOTS=1 \\
    LLS_TEST_MODE=1 ENGINE_HOST=mock AUTH_MODE=test DEPLOYMENT_ID=dev TLS_MODE=off DATA_DIR=/tmp/lls-dev \\
      .venv/bin/python -m lean_llm_serve

then run `.venv/bin/python examples/priority_trace.py`. The admin request takes the spare slot at once,
while the invited requests queue behind each other (see `queue_ms`). Standard library only.
"""

import json
import sys
import threading
import time
import urllib.request

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000"
MODEL = "qwen3-30b-a3b-instruct-2507"
T0 = time.monotonic()


def call(key: str, label: str, rows: list) -> None:
    body = {"model": MODEL, "messages": [{"role": "user", "content": "Summarize the release notes"}], "max_tokens": 24}
    req = urllib.request.Request(
        BASE + "/v1/chat/completions",
        json.dumps(body).encode(),
        {"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
    )
    sent = time.monotonic() - T0
    with urllib.request.urlopen(req) as r:
        usage = json.loads(r.read())["usage"]
        rows.append(
            (
                label,
                r.headers["x-lls-tier"],
                r.status,
                sent,
                r.headers["x-lls-queue-wait-ms"],
                time.monotonic() - T0,
                usage["completion_tokens"],
            )
        )


def main() -> None:
    rows: list = []
    threads = []
    plan = [
        ("p1:guest", "guest #1", 0.05),
        ("p1:guest", "guest #2", 0.05),
        ("p1:guest", "guest #3", 0.35),
        ("p0:admin", "admin #1", 0),
    ]
    for key, label, pause in plan:
        t = threading.Thread(target=call, args=(key, label, rows))
        t.start()
        threads.append(t)
        time.sleep(pause)
    for t in threads:
        t.join()
    print(f"{'request':<10} {'tier':<5} {'status':<7} {'sent_s':>7} {'queue_ms':>9} {'done_s':>7} {'tokens':>7}")
    for label, tier, status, sent, queue_ms, done, tokens in sorted(rows, key=lambda r: r[3]):
        print(f"{label:<10} {tier:<5} {status:<7} {sent:>7.2f} {queue_ms:>9} {done:>7.2f} {tokens:>7}")


if __name__ == "__main__":
    main()
