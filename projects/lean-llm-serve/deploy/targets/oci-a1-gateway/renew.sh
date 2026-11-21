#!/bin/sh
# One-shot certificate issue or renewal. Safe to run at any time and at every boot: while the certificate is not due
# it does nothing. Run from cron every 12 h (RUNBOOK.md). Exits non-zero when issuance fails; the gateway keeps
# serving the old certificate until it expires.
set -eu
cd "$(dirname "$0")"
exec docker compose --profile renew run --rm --service-ports certbot
