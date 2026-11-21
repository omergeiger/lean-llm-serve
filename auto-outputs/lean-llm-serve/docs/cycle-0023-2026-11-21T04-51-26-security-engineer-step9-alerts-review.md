# Security-engineer: step 9 review
- Blocking defect fixed: unguarded _record_stage could stop on_cap and cause 500s; now logged as stage_record_failed and cap still fires.
- Fixed: alerts status ignored SMTP_PASSWORD_FILE; address regex now ASCII name@host only.
- Open (low): R23 `lls alerts test` unthrottled (operator only); R24 stage whose 4 attempts fail is never emailed (low-medium); password file owner unchecked, EHLO sends hostname.
- threat-model.md section 10 added. `.venv/bin/python -m pytest -q` -> 475 passed; ruff clean.
