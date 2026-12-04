---
document_id: RUN-TRIAGE
title: Northstar Cloud initial incident triage
document_type: runbook
version: 1.1
effective_date: 2026-11-01
---
## API outage triage {#initial}
For API unavailable, HTTP 503 errors or a demo API outage, capture the affected service, first observed time, impact and unverified symptoms. Ask an operator to inspect request error rate, latency percentiles and service health. Correlate recent deployment time before proposing a diagnosis. Do not claim that dashboards were inspected unless an authorized tool actually returned them.

## Evidence collection {#evidence}
Record observations separately from assumptions. Link the current severity, escalation and ticket policies. Open an incident ticket with mandatory fields, assign an owner and await human approval. Read-only diagnostics are recommendations for an operator; OpsPilot currently performs no diagnostic network action.
