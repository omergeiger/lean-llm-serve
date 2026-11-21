# Security-engineer turn, cycle 46: PRD v6 review (round 1)

Comments in the PRD Review Log as R-S-14..27, all Pending. M1/M1.5 guarantees (auth, quotas, cap, retention, CSP) not weakened.
High: R-S-14 fetch SSRF controls and own switch; R-S-15 prompt-injection controls in code (allow-list re-check, limits, audit of outbound queries, results as data); R-S-16 MCP/child process isolation (scrubbed env, no store access, caps, kill); R-S-17 MCP supply chain and tool poisoning (pin at image build, pin descriptions); R-S-18 session isolation by key+session, no existence oracle, delete purges copies; R-S-19 P1 promise: hash or disclose client session_id, no leaks in logs, canary test (agrees with OQ-19 a).
Medium: R-S-20 notes need owner approval; R-S-21 concurrent run, paused-run and daily P0 soft limits; R-S-22 tool name shadowing, sanitized errors; R-S-23 text-span check needs bounded input or child process (differs partly from R-A-29); R-S-24 web search query limits and credential hygiene; R-S-25 new routes under rate limit, body caps, FR-9; R-S-26 UI tool blocks as plain text, CSP unchanged.
Low: R-S-27 switches-off test returns M1 JSON 404.
Open residual risks: MCP network denial (OQ-21), injection of a misled model.
