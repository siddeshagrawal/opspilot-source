---
document_id: HIST-2026
title: Synthetic Northstar Cloud incident examples
document_type: historical
version: 1.0
effective_date: 2026-11-20
---
## Aurora API deployment incident INC-1042 {#inc-1042}
On 12 October 2026, the fictional Aurora API returned HTTP 503 errors after release aurora-42. Platform On-call correlated the release with failures; a human incident commander authorized rollback. Recovery was observed after rollback. This historical example does not prove a new incident has the same cause or grant approval for another rollback.

## Ledger connection incident INC-1091 {#inc-1091}
On 3 November 2026, the fictional Ledger service reported SQLSTATE 53300 and connection acquisition timeouts. Database On-call found an application pool leak and reviewed transaction risk before an authorized restart. An old draft suggested immediate session termination; that draft is not current guidance. POL-CHANGE version 2.0 requires explicit approval, and RUN-DB recommends investigation before changes.
