# security-engineer: M1.5 U6 threat-model re-check (cycle 41)
- threat-model.md section 19: T44-T51 built and tested; R-S-1, R-S-2, R-S-3 closed; R-S-4..R-S-13 closed. New residual R40-R43.
- 302 UI-related tests passed in the engineer's run.
- Doc wording fixes in onboarding, api, operator-guide, ui-manual-checklist (privacy wording, retry wording).
- D-U6-1 (low, no code change): P0 turn may be stored when the connection drops after generation finished, the auto-retry then stores a second row; notice slightly imprecise. Optional human rewording.
- No blockers.
