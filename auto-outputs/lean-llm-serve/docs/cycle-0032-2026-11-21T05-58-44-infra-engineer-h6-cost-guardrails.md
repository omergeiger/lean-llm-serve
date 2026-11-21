# Infra-engineer: H6 cost-guardrail checklist
- Added section 13 to deploy/RUNBOOK.md (plus pointer in section 0): RunPod prepaid credit, auto-pay off, top up difference to $20 on the 1st, low-balance email, Secure Cloud only, Oracle Free Tier only, no extra paid items, meter stages 70/85/100 and alert settings, `lls budget set`, HOST_MAX_UPTIME_H, IDLE_MINUTES, monthly routine.
- Worst-case overshoot: $0 over loaded credit (PRD tolerates $22).
- Own additions: $1.75/month volume from same balance; >10% meter vs spend gap rule of thumb.
- Non-code; no tests run.
