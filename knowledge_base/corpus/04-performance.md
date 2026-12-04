---
document_id: RUN-PERF
title: Application performance degradation runbook
document_type: runbook
version: 1.0
effective_date: 2026-11-01
---
## Latency and saturation {#latency}
Slow responses, elevated p95 latency and request timeouts may indicate saturation. Ask an operator to compare request volume, CPU, memory pressure, dependency latency and error rate against the previous healthy interval. Distinguish observed evidence from suspected causes. Check whether degradation follows a release; correlate with RUN-DEPLOY.

## Safe recommendations {#mitigation}
Recommend read-only investigation before a configuration change. Scaling, restarts and traffic changes require change approval under POL-CHANGE. A historical successful restart is not permission to restart production. Record impact and provisional ownership in the incident ticket under POL-TICKET.
