#!/bin/sh
# Runs inside the certbot container after a certificate is issued. Copies the key and chain to the TLS volume with the
# owner (10001) and modes the service requires (key mode 600), replacing each file atomically. Key first, so a reload
# that fires between the two moves fails and keeps the old certificate (retried within 60 s).
set -eu
umask 077
src="${RENEWED_LINEAGE:?}"
out=/tls-out
for f in privkey.pem fullchain.pem; do
    cp "$src/$f" "$out/$f.new"
    chmod 600 "$out/$f.new"
    chown 10001:10001 "$out/$f.new"
    mv "$out/$f.new" "$out/$f"
done
chmod 644 "$out/fullchain.pem"
echo "lls: certificate files updated"
