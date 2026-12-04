---
document_id: RUN-DB
title: Database connection exhaustion runbook
document_type: runbook
version: 1.2
effective_date: 2026-11-01
---
## SQLSTATE 53300 and pool exhaustion {#connections}
SQLSTATE 53300, too many connections, exhausted connection pools and connection acquisition timeouts indicate possible database connection exhaustion. Ask Database On-call to inspect active connections, pool utilization, idle transactions and recent application releases. Compare the pool configuration with the documented capacity. Do not invent a connection count or claim the database was queried.

## Mitigation constraints {#mitigation}
Do not recommend killing database sessions or raising max_connections without Database On-call review and change authorization. These actions may disrupt transactions or exceed memory limits. Draft an incident ticket with unverified impact and Database On-call ownership. POL-CHANGE applies even if a historical incident used a restart.
