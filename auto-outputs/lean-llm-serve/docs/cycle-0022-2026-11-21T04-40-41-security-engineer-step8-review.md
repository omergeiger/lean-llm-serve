# Security-engineer: step 8 review (cycle 22)
No blockers. Fixed: (1) queued request now re-checks budget after slot grant (get_slot in api/chat.py), returns budget_cap_reached; (2) rate 0 treated as unknown (NULLIF) and charged at ENGINE_MAX_USD_H. Open Low: refused socket connections and unknown commands not audited, audit write failure swallowed; AF_UNIX path length with long DATA_DIR (R21). Verified S17, S18, T31, T32. threat-model.md section 9 added, R20-R22.
Result: `.venv/bin/python -m pytest -q` -> 436 passed; ruff clean.
