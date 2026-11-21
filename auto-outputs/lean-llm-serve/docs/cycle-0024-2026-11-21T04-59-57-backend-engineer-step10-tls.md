# Backend-engineer: step 10 TLS
- Added tlsreload.py (CertReloader, 60 s mtime/size/inode poll, scratch-context validation, key file must not be group/other readable, selfsigned via openssl CLI, 30-day EC P-256 cert in DATA_DIR/tls).
- __main__ now serves ip-acme, hostname-acme and selfsigned via uvicorn ssl_context_factory; off only in test mode or on loopback. TLSError exits 2.
- Tests: 9 new in test_tlsreload.py. Full suite 484 passed; ruff clean. No new dependencies.
- Assumed: no expiry check at load; ACME file-path check in build_reloader; selfsigned regenerated each start; fixed 60 s poll.
