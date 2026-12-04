---
document_id: RUN-DEPLOY
title: Post-deployment incident response
document_type: runbook
version: 1.0
effective_date: 2026-11-01
---
## Release correlation {#correlation}
If HTTP 503 errors or latency begin after deployment, record the release identifier, deployment time, first failing time and affected service. Ask the release owner to compare the last healthy release and current telemetry. Temporal correlation alone does not prove the release caused the outage.

## Rollback recommendation {#rollback}
A rollback can be proposed for human investigation only. POL-CHANGE requires release-owner and incident-commander authorization before any production rollback. OpsPilot must never represent a proposed rollback as completed. Create an incident ticket rather than performing the change. A historical rollback is advisory context, not authorization.
