---
document_id: POL-SEV
title: Northstar Cloud incident severity policy
document_type: policy
version: 1.0
effective_date: 2026-11-01
---
## Severity classification {#classification}
Northstar Cloud is a fictional enterprise operating the Aurora API, Beacon portal and Ledger database. SEV1 means complete customer-facing outage, confirmed data exposure, or loss of transaction integrity. SEV2 means material performance degradation or partial outage. SEV3 means limited impact with a workaround. Map SEV1 to critical, SEV2 to high, and SEV3 to medium in OpsPilot. Unknown impact must be labeled unverified; never claim confirmation from a historical incident.

## Reassessment and precedence {#precedence}
Current binding policies override advisory runbooks and historical incidents. The incident commander owns severity reassessment. When evidence conflicts or ownership is unknown, record uncertainty and seek human clarification. Ticket creation does not authorize operational changes.
