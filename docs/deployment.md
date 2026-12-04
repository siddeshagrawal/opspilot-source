# Installation and deployment

Start with the exact Windows PowerShell and Docker commands in [README](../README.md). Python 3.11/3.12 and the pinned requirements are supported. Deterministic mode requires no provider credential. Public reviewer usage is described in [the user guide](user-guide.md).

## Configuration boundaries

- Local operator development: `DEPLOYMENT_MODE=local`, nonempty `APP_AUTH_TOKEN`, `EXECUTION_MODE=dry_run`, `ZERO_API_SPEND=true`. Keep localhost-only; do not expose convenience mode.
- Hosted mode: four distinct secrets of at least 24 characters—`APP_AUTH_TOKEN`, `REVIEWER_AUTH_TOKEN`, `OPERATOR_LOGIN_PASSWORD`, `REVIEWER_LOGIN_PASSWORD`. Never share the first three. The isolated public guest demo uses no visitor password.
- Use absolute persistent paths for `OPSPILOT_DATA_DIR` and `OPSPILOT_INDEX_DIR`, with the index under the data root. Supply credentials at runtime, never in an image or Git.
- Chat and embeddings are independently configurable. Optional Gemini needs actual account/model free eligibility and disabled paid billing. Zero-spend mode blocks paid OpenAI calls. Failures never silently change providers or use deterministic answers.
- Real GitHub mode requires a dedicated allowlisted destination and explicit private operator setup; it is disabled in the public demo. [GitHub integration](github-execution.md).

## One-container topology

The existing Dockerfile packages the backend, frontend, corpus and evidence. The container supervisor checks writable storage and index readiness, starts Uvicorn on `127.0.0.1:8000` with one worker, waits for readiness, then starts Streamlit on `0.0.0.0:$PORT`. Expose only the authenticated frontend. `scripts/container_health.py` checks both internal readiness and frontend health. Dynamic `PORT` was tested at 9876 locally; the live demo forwards port8501.

The ordinary supervisor never silently ingests a live index. Explicitly ingest the chosen index before startup, as shown in README. Provider/model/dimension namespaces isolate incompatible indexes. Never point deterministic mode at a learned index and pretend the embeddings are equivalent.

## Railway reviewer deployment

The public synthetic service additionally sets `PUBLIC_GUEST_DEMO=true`. This enables a branded landing page and one-click signed reviewer session; it rejects unsafe configuration and disables all API writes, including operator-token writes. Keep the flag false for private operator deployments. Only use a dedicated synthetic volume; never repoint it at original runtime history. Reload returns to the landing page without deleting workflows.

The independently hosted demo runs on an account directly verified as Free, with $5 monthly included usage, no payment method and stop-at-credit behavior. One service, one worker, one 500 MB dedicated persistent volume mounted at `/var/lib/opspilot`; public HTTPS forwards only Streamlit. No provider/GitHub credentials are supplied, no existing unrelated service is modified, and no paid upgrade is enabled.

Start command: `python -m scripts.reviewer_start`; health path: `/_stcore/health`. `RAILWAY_RUN_UID=0` permits the helper to repair a root-owned mount, reject symlinks and drop supplementary groups/UID/GID to10001 before ingestion or networking. The serving application is not root. The helper requires hosted/deterministic/dry-run/zero-spend settings, rejects live credentials and seeds only one safely paused synthetic request if history is empty. Later demonstration fixtures are separately labeled automated examples. It never auto-approves on startup.

Local capped qualification used 500,000,000 bytes RAM, no extra swap and one CPU. Reviewer rendering peaked at268,029,952 bytes; initial cloud peak was224,391,168 bytes. These are small-workload observations, not capacity guarantees. Disk-backed workflow state survived actual cloud restart. Browser reload may require re-entry through Explore Demo, while saved workflows remain durable.

Serverless is enabled. Cold starts, finite shared credits and provider limits mean best-effort availability, not an SLO. Close unused browser sessions, monitor grant consumption and keep an independent backup. A usage hard limit above the free grant is not itself proof of zero paid liability. [Official Railway Free plan](https://docs.railway.com/pricing/free-plan) · [Volume behavior](https://docs.railway.com/volumes).

## Backup and restore

Stop the single writer before copying SQLite/Chroma state. `scripts/backup_stopped.py` and `scripts/restore_stopped.py` provide quiesced archive handling; use their `--help` for source/destination arguments. Do not copy live WAL files independently or attach one writable volume to multiple instances. Verify workflow IDs, approval state, index fingerprint and ledger counts after restoration. Backups and local deployment env files are Git-ignored and must remain private.

Do not bypass device Application Control if local tooling is blocked. Use a legitimately approved interpreter/runtime or the Docker route. Deployment must never require disabling CORS, XSRF or authorization.
