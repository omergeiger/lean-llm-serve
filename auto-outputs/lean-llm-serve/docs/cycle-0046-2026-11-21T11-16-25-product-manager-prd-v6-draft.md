# Product-manager turn, cycle 46: PRD v6 draft (O8)

- Wrote PRD v6 (status Draft) in projects/lean-llm-serve/docs/prd.md: v5 plus M2 scope. M1 and M1.5 requirements unchanged; errata E-1 to E-3 stand.
- Every M2 feature is off by default; with all switches off the service behaves as M1 + M1.5. A precedence table lists the earlier requirements M2 extends when a switch is on.
- New: personas (agent app developer, chat user), US-18..25, FR-54..76, NFR-21..26, SM-11..15, A-14..18, section 3.6 (agentic TextAuditAI workload, read-only summary), M2 roadmap, M2 non-goals.
- Invited users: content still never stored; only metadata such as session_id.
- Open Questions proposed: OQ-18 split M2a/M2b (rec: split), OQ-19 invited-user access (rec: client-run tool calling only), OQ-20 web search provider [external], OQ-21 MCP servers [external], OQ-22 memory kind, OQ-23 run limits, OQ-24 context setup, OQ-25 admin chat history in UI.
- No code, deploy files or runbook touched; TextAuditAI read-only.
