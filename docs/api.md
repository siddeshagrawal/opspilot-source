# API reference

The operator API is private at `http://127.0.0.1:8000`. Its OpenAPI/Swagger is available locally at `/docs`. The public demo hostname exposes Streamlit only; it is not an API base URL. Protected requests use `Authorization: Bearer <your local token>`. Never reuse or publish the backend token as a reviewer login password.

| Method/path | Behavior |
|---|---|
| GET `/health`, `/ready` | Process/runner health and readiness |
| POST `/workflows` | Synchronous typed workflow start |
| POST `/workflow-jobs` | Durable asynchronous submission; `Idempotency-Key` required |
| GET `/workflows`, `/workflows/{id}` | Persisted history/detail including evidence, review and execution |
| GET `/workflows/{id}/progress?after=0` | Cursor-based persisted activity/job/interrupt information |
| POST `/workflows/{id}/clarification` | Answer the exact active native clarification interrupt |
| POST `/workflows/{id}/decision-jobs` | Durable current-generation decision or requested change |
| POST `/workflows/{id}/decision` | Exact-payload approval/rejection; requested changes route to durable interaction |
| POST `/workflows/{id}/retry` | Bounded eligible reasoning recovery |
| POST `/workflows/{id}/reconcile` | Inspect/recover an uncertain existing action; no new authorization |
| GET `/knowledge/status` | Index readiness, identity/counts and integrity |
| GET `/workflows/{id}/lifecycle` | Observations and local coordination tasks |
| POST `/workflows/{id}/sync-issue` | Read-only sync of an already confirmed GitHub issue |
| POST `/workflows/{id}/tasks/{task_id}` | Operator-confirmed local coordination note |
| GET `/workflows/{id}/closure-draft` | Evidence-backed draft; recovery remains unverified |

Reviewer bearer tokens permit GET only; all write routes return403. Missing/bad credentials return401; invalid typed input422; stale/ineligible decisions409. Asynchronous routes return202 and synchronous creation201. Consult generated OpenAPI for full request/response fields.

```powershell
# Local deterministic/dry-run backend only; APP_AUTH_TOKEN was configured by you.
$headers = @{ Authorization = "Bearer $env:APP_AUTH_TOKEN"; 'Idempotency-Key' = [guid]::NewGuid().ToString() }
$body = @{title='Synthetic API latency';service='Aurora API';description='HTTP 503 after a synthetic deployment; impact unverified. Coordination only; no infrastructure change.'} | ConvertTo-Json
$workflow = Invoke-RestMethod 'http://127.0.0.1:8000/workflow-jobs' -Method Post -Headers $headers -ContentType 'application/json' -Body $body
Invoke-RestMethod "http://127.0.0.1:8000/workflows/$($workflow.workflow_id)" -Headers $headers
```

Inspect the current interrupt, evidence, action and hash before a decision. Include current workflow ID/generation for interactive decisions. Never reuse an old hash or infer approval from model acceptance. An API request does not authorize infrastructure remediation. [Workflow guide](user-guide.md) · [Schemas](../opspilot/schemas.py) · [Security](security-access.md).
