# Authorized external execution

## Scope and contract

`EXECUTION_MODE=dry_run` remains the default. `github` explicitly requires token, owner and repository;
it never falls back to simulation. Agent mode (`OPSPILOT_MODE`) is independent. The sole real operation
is creating one incident coordination issue in the configured github.com repository. No contents,
administration, remediation, paging, labels or arbitrary HTTP capabilities are provided.

Payload version 3 adds execution mode, operation, owner/repo and stable workflow/action IDs to the typed
action. The application renders the full effective issue body BEFORE independent risk review and approval.
It includes incident information, ownership, proposed steps, assumptions, evidence and an approved unique
HTML-comment marker. After approval, the adapter sends exactly the approved title/body to the approved
destination; no LLM runs or rewrites content after approval. All action fields are included in canonical
SHA-256 hashing with a version-3 domain prefix. Correlation UUIDs avoid a circular hash-in-body dependency.

Version-1/2 checkpoints remain inspectable but cannot authorize version-3 actions. SQLite ledger migration
is additive: existing records are retained as legacy. No workflow data is deleted. Start new workflows after
re-ingesting the updated synthetic ticket policy (POL-TICKET 1.1).

## Authorization boundaries

Application bearer authentication protects workflow and reconciliation routes. Before resume, code checks
review/policy gates, payload hash, action mode/destination and index integrity. It durably records the exact
approved action hash, approval decision and a hash of the reviewed plan/evidence context. Execution separately
checks that durable authorization, so a forged state dict or direct executor call is insufficient.
The adapter validates the operation, allowlisted repository and marker again. Mode/destination changes require
a new workflow. Tokens are SecretStr configuration and never enter graph state, action bodies, ledger results
or event metadata. Provider error bodies/headers are not copied to exceptions or responses.

The HTTPX client has a fixed `https://api.github.com` origin, explicit timeout, `trust_env=False`, no redirects,
recommended media headers and a pinned API version. Paths contain only validated owner/repo slugs.
Response IDs and github.com issue URLs are typed/validated; unexpected payloads produce uncertainty.
Repository names are case-insensitive in response URL validation. Redirects are intentionally not followed
because repository renaming requires explicit allowlist review.

## Ledger lifecycle and recovery

The existing executions table retains unique workflow/action IDs and adds lifecycle/mode/update columns.
Separate additive tables hold durable authorization, sanitized attempt history and repository cooldowns.

```mermaid
stateDiagram-v2
    [*] --> prepared: approved intent committed
    prepared --> simulated: dry_run
    prepared --> in_flight: GitHub intent committed before POST
    in_flight --> succeeded: validated 201 and local commit
    in_flight --> failed: explicit rejection response
    in_flight --> unknown: timeout / server error / uncertain response
    in_flight --> unknown: restart or local confirmation unavailable
    unknown --> succeeded: read reconciliation confirms exact marker and payload
    unknown --> unknown: not found / errors / page cap / conflicting markers
```

All graph operations remain serialized by the existing process lock; direct executor entry points additionally
share a process-wide execution lock. Run one backend process/worker. The intent becomes `in_flight` before
any POST. Replays reuse terminal results, and in-flight/unknown replays perform reads only. SQLite uniqueness
provides local duplicate protection; it does NOT make a cross-system transaction or exactly-once guarantee.

There are no automatic POST retries, including 401/403/404/422/429, timeouts, redirects and server failures.
Explicit authentication/permission/repository/validation/rate-limit rejections become `failed`; server errors,
network ambiguity and malformed/mismatched success responses become `unknown`. A failure while committing
confirmation leaves durable in-flight intent available for later reconciliation. A crash before dispatch can
also conservatively strand an in-flight record even if no issue was actually created.

`POST /workflows/{workflow_id}/reconcile` performs bounded `GET /repos/{owner}/{repo}/issues` reads with
`state=all`, explicit pagination and PR exclusion. It does not use search indexing. A unique exact marker
and matching title/body confirm the issue. Empty results never authorize another POST. Multiple markers,
modified bodies, page limits, deleted/inaccessible issues and read errors remain uncertain for operator review.
Successful reconciliation schedules only the reporting graph node. It does not reapprove or execute anything.

Safe GET retries are bounded for network/server/rate-limit failures. Retry-After/rate-reset guidance is honored;
when the delay exceeds the small configured request-driven retry budget, the request stops and a repository
cooldown persists. The system never shortens the provider's delay just to fit its budget. Reads are sequential.

## Observability and limits

Workflow details expose the effective action, ledger outcome, issue URL and attempt history. Lifecycle events
include action/workflow IDs, mode, preparation, request/reconciliation attempts, HTTP status, duration,
failure category and confirmed issue ID/URL. Raw response bodies and authorization headers are excluded.
Reporting separates simulated completion, confirmed GitHub success, confirmed failure and uncertainty.

Known limitations: one process, shared bearer authorization without user identities/roles, bounded issue-list
coverage, and no automatic resolution if a human changes/removes the marker. A new workflow has a new action ID
and can deliberately create a semantically duplicate ticket. Live permissions/repository settings and provider
behavior still require manual verification. Testing does not certify production readiness or semantic policy entailment.

References: [issue creation](https://docs.github.com/en/rest/issues/issues#create-an-issue),
[repository issue listing](https://docs.github.com/en/rest/issues/issues#list-repository-issues),
[rate-limit guidance](https://docs.github.com/en/rest/using-the-rest-api/best-practices-for-using-the-rest-api).
