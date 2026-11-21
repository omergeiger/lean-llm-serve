# Security-engineer - H3 Harden review (cycle 30)
- threat-model.md section 14 added; R17 decision AD-60: output depth cap 16 (done, structured.py) plus part 2 for H8 (refuse cyclic $ref/$dynamicRef/$recursiveRef, cap 8 $ref per schema). R17 Medium until part 2 lands.
- New residuals R38 (S25 stage never decreases after cap raise; no emails up to highest stage), R39 (uvicorn proxy_headers default).
- Wording for H7: operator-guide.md:255 (S25), :221 (S23), :182 and onboarding.md:40 last sentence, api.md data-handling note (GQ-12).
- Tests: 508 passed at the time; ruff clean.
