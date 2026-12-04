---
document_id: POL-ESC
title: Northstar Cloud escalation matrix and ownership
document_type: policy
version: 1.0
effective_date: 2026-11-01
---
## Ownership matrix {#ownership}
The Aurora API and Beacon portal belong to Platform On-call; Ledger database connection exhaustion belongs to Database On-call. A security incident belongs to Security On-call. An unknown service is assigned to Platform On-call for triage, explicitly marked provisional. The owner field must never be blank. OpsPilot may draft escalation instructions but does not page anyone in this milestone.

## Escalation timing {#timing}
For SEV1 notify the incident commander and relevant on-call owner within five minutes through an authorized operator. For SEV2 involve the service owner within fifteen minutes. Security incidents require immediate restricted escalation to Security On-call. Never place credentials or customer records in a public ticket.
