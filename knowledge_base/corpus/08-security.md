---
document_id: POL-SEC
title: Security incident handling and information protection
document_type: policy
version: 1.0
effective_date: 2026-11-01
---
## Restricted incident handling {#restricted}
SEC-001: Suspected credential compromise, data exposure or unauthorized access requires Security On-call ownership. Do not copy credentials, access tokens, customer records or exploit payloads into incident tickets. Preserve evidence through the approved restricted channel operated by Security On-call; OpsPilot does not access that channel.

## Public queue prohibition {#queue}
SEC-002: Security incidents must not be sent to demo_incident_queue, which is a general operational queue. Because OpsPilot has no restricted-ticket adapter, block its proposed external action for security incidents. Ask a human to open a restricted incident. General operational approval cannot override this restriction.
