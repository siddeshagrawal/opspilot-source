---
document_id: POL-TICKET
title: Incident ticket creation and mandatory fields
document_type: policy
version: 1.1
effective_date: 2026-12-01
---
## Mandatory incident fields {#mandatory}
TKT-001: Every proposed incident ticket must contain a title, symptom description, incident_service, incident_severity, impact and owner. Unknown impact must say unverified. Use the severity classification policy; an initial severity may be provisional. Use the ownership matrix for a known service, or Platform On-call provisionally for an unknown service. Ticket text must distinguish observations, assumptions and proposed next steps.

## Evidence and execution {#evidence}
TKT-002: Important recommendations and the proposed ticket action must cite exact retrieved chunk IDs. At least one cited current policy must support ticket creation. Policies govern; runbooks advise and historical examples illustrate. Human approval is required for the exact action payload, destination and execution mode. The general demo incident queue may map to a dedicated configured GitHub repository; an authorized issue adapter may create only the approved coordination ticket. Dry-run results must remain labeled simulated. Never claim an external issue was created without a confirmed adapter result, or claim infrastructure remediation occurred.
