# Architect turn, cycle 46: PRD v6 feasibility review (round 1)

Comments in the PRD Review Log as R-A-21..30, all Pending for the PM.
- R-A-21 High (NFR-26, A-18): gateway has 1 core / 2 GB total; "2 GB extra" does not fit. Allow ~512 MB or an ADR-0001 amendment (free Oracle resize).
- R-A-22 High (FR-64): 32k run token limit too low; about 64k and fit the session before every model call.
- R-A-23 High (FR-64): 300 s run clock includes cold start; exclude wake wait or use 600 s.
- R-A-24 Medium (A-15, OQ-24): slots/context are hard-coded in entrypoint.sh, so "configuration only" is not true yet (ties to OQ-F); make it an M2a prerequisite.
- R-A-25 Medium (FR-60): streamed tool-call arguments cannot be validated while streaming; hold back or refuse stream+tools in M2a.
- R-A-26 Medium (FR-63): schema and tools cannot be combined in one engine call; extra call counts toward limits.
- R-A-27 Medium (FR-57/59): session delete must purge per-request admin content copies; notes retention is a new type (ADR-0007 amendment).
- R-A-28 Medium (FR-71): MCP SDK dependencies and second runtime conflict with D3.
- R-A-29 Low (FR-58): M2a drops oldest turns only, no summarizing.
- R-A-30 Info: no ADR superseded, amendments only (ADR-0001 size, ADR-0007 notes); split is sensible.
