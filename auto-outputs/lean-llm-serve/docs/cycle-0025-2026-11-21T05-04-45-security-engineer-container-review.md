# Security-engineer, cycle 25: container review
- Blocking fix: image no longer sets LISTEN_HOST=0.0.0.0 (default loopback, fail closed); compose sets it explicitly with loopback publish.
- hashes.sh resolver pinned by digest; chmod a+rX,go-w /app added.
- threat-model.md section 12, R29 (compose is test-mode, prod needs separate file), R30 (no provenance/CVE scan, manual digest bumps), R31 (volume unencrypted at rest; hashes cover cp312 manylinux only).
- Production publish/ACME mount packaging needs review when written.
