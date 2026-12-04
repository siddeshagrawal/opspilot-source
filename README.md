# OpsPilot 2.0
### From incident uncertainty to controlled action.

**Agentic IT incident coordination: evidence-backed plans, independent risk review, durable human decisions and authorized execution.**

Incident responders must reconcile incomplete reports, locate policies and runbooks, coordinate ownership and obtain approvals. OpsPilot brings that manual coordination into an evidence-grounded response plan and ticket, subject to human authorization of the exact action. **It does not remediate infrastructure.** Built for AGENTFORGE 2026, Personal AI Assistants & Autonomous Productivity.

**[Explore live demo](https://opspilot-reviewer-production.up.railway.app) · [Watch demo video](https://www.youtube.com/watch?v=UwH3bmczsGs) · [Architecture](docs/architecture.md) · [Documentation](docs/user-guide.md) · [Quick Start](#run-without-api-credentials--windows-powershell) · [API Guide](docs/api.md) · [Evaluations](docs/evaluation.md)**

**One click:** Open the live application and select **Explore Demo**. No password, email or registration required.

Guest access grants **read-only access to isolated synthetic data**. Start with the **Clarify, revise, coordinate** scenario card. Private operator authentication remains separate. [Reviewer guide and limitations](docs/public-reviewer-demo.md).

<a id="demo-video"></a>
[![Watch the OpsPilot demonstration — from incident uncertainty to controlled action](https://img.youtube.com/vi/UwH3bmczsGs/hqdefault.jpg)](https://www.youtube.com/watch?v=UwH3bmczsGs)

**[Watch OpsPilot in action on YouTube](https://www.youtube.com/watch?v=UwH3bmczsGs)** — the hosted synthetic reviewer experience and separately recorded live AI / external-integration evidence have distinct scopes; the evidence below labels each explicitly.

![Actual cloud-hosted OpsPilot landing; one-click read-only synthetic demonstration](docs/images/cloud-landing.jpg)

OpsPilot turns fragmented incident reports and operational policies into a reviewed response plan. People retain authority over the exact action, while durable workflows preserve evidence, revisions and execution outcomes.

## What you can do

Live application: **[Open the independent Railway reviewer demo](https://opspilot-reviewer-production.up.railway.app)** using the reviewer access above. Hosted reasoning/embeddings and approval decisions are clearly labeled deterministic fixtures; receipts are simulated. Actual Gemini reasoning, semantic retrieval and the earlier real GitHub issue are separately verified historical evidence, not new hosted execution.

[Deployment guide](docs/deployment.md): the hosted service has a private backend and persistent volume. Public HTTPS login, WebSocket transport and cloud restart persistence are verified; browser reload may require selecting Explore Demo again without losing saved workflows.

The hosted experience is read-only. To create incidents and make decisions yourself, run the isolated offline demonstration below. It needs no API credentials and never creates a real GitHub issue.

## Beyond the demo

![Recorded real Gemini stages; this workflow executed a simulation](docs/images/recorded-live-agent-history.jpg)

These are actual captures, not mockups. The overview is cloud-hosted deterministic data; the agent-history image is a separately recorded real Gemini run with simulated execution. Historical completed reasoning is not newly running inference. [Evidence index](docs/evidence/index.md).

### Reliability by design

- Five views: **Overview, New Incident, Workflow Workspace, Knowledge Base, Evaluations**.
- Structured Intake, focused Knowledge query/assessment, evidence-grounded Planning and independent Risk/Compliance roles, with bounded conditional feedback.
- Persistent semantic/keyword RAG, policy/runbook/history lanes, exact source provenance and step-level model-assessed support.
- Native clarification; human-requested plan/evidence/fact revisions; generation-bound approval/rejection; exact action hashing.
- Asynchronous durable serial runner, disk checkpoints, atomic job claims, real event polling, restart and bounded recovery.
- Explicit simulated execution or a real allowlisted GitHub coordination issue; durable intent, execution ledger, safe-read retries and uncertain-outcome reconciliation.
- Reviewer/operator authorization, read-only issue observations, human-confirmed local coordination tasks and unverified closure preparation.

Evidence materially affects eligibility. Missing policies, unsupported recommendations and unresolved mandatory violations prevent execution. Historical examples never grant authorization. A model verdict never replaces human approval.

![Four actual cloud-hosted synthetic scenario entry points](docs/images/cloud-overview.jpg)

**Future scope, not implemented:** infrastructure remediation, a write-enabled shared sandbox, individual SSO/multi-tenancy, distributed workers and enterprise load/SLO certification.

## Product journey and architecture

```mermaid
flowchart LR
  A[Incident signal] --> B[Clarify & classify]
  B --> C[Retrieve & assess evidence]
  C --> D[Plan & independent review]
  D --> E{Human decision}
  E -->|Approve exact payload| F[Controlled coordination ticket]
  E -->|Revise| D
  E -->|Reject| G[Stop without execution]
```

<details>
<summary>Explore the actual durable StateGraph</summary>

```mermaid
flowchart TD
  UI[Authenticated Streamlit] --> API[FastAPI scoped authorization]
  API --> Runner[SQLite durable serial job runner]
  Runner --> Intake[Intake Agent]
  Intake -->|material unknowns| Clarify[Native clarification interrupt]
  Clarify -->|unverified answers| Intake
  Intake --> Query[Knowledge query generation]
  Query --> RAG[Policy / runbook / historical hybrid retrieval]
  RAG --> Assess[Evidence assessment and integrity gates]
  Assess -->|one reformulation| Query
  Assess -->|sufficient| Plan[Planning Agent]
  Plan --> Bind[Render and bind effective payload]
  Bind --> Review[Independent risk and support review]
  Review -->|maximum two automated revisions| Plan
  Review -->|acceptable| Approve[Native exact-payload approval interrupt]
  Approve -->|human changes| Revise[Invalidate approval; increment generation]
  Revise -->|plan| Plan
  Revise -->|evidence| Query
  Revise -->|facts| Intake
  Approve -->|approved| Gate[Independent execution authorization and ledger]
  Gate --> Execute[Simulated ticket or allowlisted GitHub issue]
  Execute --> Report[Receipt and lifecycle]
  Assess -->|insufficient| Block[Safe blocked reporting]
  Review -->|blocked / revision limit| Block
  Approve -->|rejected| Report
  Runner --- Disk[Application DB + LangGraph checkpoints + Chroma/FTS5]
```

</details>

| Role | Model responsibility | Application responsibility |
|---|---|---|
| Intake | Classify category/severity; ask material questions | Typed validation and bounded clarification |
| Knowledge query/assessment | Focus queries; judge relevance/sufficiency/conflicts | Required-section coverage, provenance, snapshot and retry caps |
| Planning | Ground recommendations/action; expose assumptions | Canonical evidence resolution and application-owned effective payload |
| Independent review | Policy findings and per-step supported/unsupported/uncertain judgments | Mandatory guards, support coverage, revision limits and human gate |

These are distinct structured reasoning roles called serially, not a parallel worker cluster. [Architecture](docs/architecture.md) · [Engineering decisions and source map](docs/engineering.md).

### RAG and evidence intelligence

The verified fictional Northstar Cloud index contains **12 documents / 24 chunks**. Metadata/heading-aware bounded ingestion uses stable IDs, handles updates/removals and reuses unchanged vectors. Chroma supplies learned semantic retrieval; SQLite FTS5 supplies BM25. Reciprocal Rank Fusion combines ranked lists with deduplication, metadata filters and bounded context. Scores are not confidence probabilities.

Binding policies take precedence over advisory runbooks and history. Filtered keyword supplementation retrieves missing required sections; it does not invent evidence. Provider/model/dimension namespaces isolate incompatible indexes. Dirty manifests and snapshot checks fail closed on incomplete ingestion or changed evidence.

Planner/reviewer select short request-local evidence handles; the application resolves canonical IDs and hydrates exact passages. **Valid provenance does not prove semantic entailment.** Independent support judgment remains model-assessed; injection-pattern quarantine is heuristic, not a complete defense.

### Durability, authorization and execution

`SqliteSaver` uses workflow ID as thread ID. Native `interrupt()` and `Command(resume=...)` persist clarification/approval. A separate application DB stores jobs, projections, events, authorization and execution attempts. Atomic claims, an OS-held lease and one backend worker define the supported single-instance strategy. Cursor polling displays actual progress; eligible recovery checks provider/model, mode and evidence identity.

The complete versioned action—including destination, mode and rendered body—is hashed before approval. Generation and context hashes bind the decision to reviewed state. The execution service independently verifies authority. New rendering never rewrites historical approved payloads.

The HTTPX GitHub adapter uses a fixed API origin, repository allowlist, timeouts and bounded safe GET retries. Intent is durable before POST. Ambiguous outcomes reconcile a unique approved marker through repository issue listing, not delayed search indexing. Unresolved outcomes require operator review; **no distributed exactly-once guarantee spans SQLite and GitHub**.

### Security and zero spend

Hosted mode requires four distinct server-side secrets. Reviewers have GET-only backend access; hidden buttons are supplementary. Role login passwords are separate from backend tokens. The container publishes only the authenticated frontend on localhost; FastAPI remains private.

Gemini requires owner-confirmed free-tier eligibility. Persistent attempt/day caps, pacing, token reservations, timeouts and bounded retries apply. Missing usage remains unknown. `ZERO_API_SPEND=true` blocks OpenAI. Failure never silently switches to paid providers or deterministic agents. Local counters cannot audit billing or know other clients' quota consumption.

## Real evaluation and failure evidence

| Evidence | Measured result | Scope |
|---|---|---|
| Full regression, 7B | **200 passed**, zero failures/errors/skips, 559.95 s | Offline deterministic/mocked engineering tests |
| Final minor-fix groups, 8A | **49 passed**, 230.80 s | Rendering, GitHub/approval and interaction tests; not a new full suite |
| Enhanced live, 7B | Two workflows completed through native approval and simulated execution | Includes restart, clarification, human revision, stale decision 409 and two explicit recoveries after distinct HTTP 503s |
| Frozen deterministic/adversarial | 10/10 routing, eligibility and no-execution checks | Not a live semantic quality score |
| Real GitHub execution | Earlier owner-approved issue #1; HTTP 201; later exact-payload read verification | Historical action, not a new release-verification write |
| Linux runtime | Checkpoint reconstruction, volume replacement, backup/restore, role and duplicate safeguards passed | Local single-instance Docker, not cloud certification |

Fixed genuine Gemini retrieval evaluation: 12 answerable and three unsupported queries, with expected sources defined before evaluation.

| Mode | Recall@5 | MRR@5 |
|---|---:|---:|
| Semantic | 0.972222 | 1.000000 |
| Keyword | 0.888889 | 0.833333 |
| Hybrid | 0.972222 | 0.891667 |

Hybrid superiority is **not** claimed. Unsupported handling includes a lexical abstention baseline. Failed attempts and HTTP 400/503 responses remain part of the evaluation scope. A security-assessor ownership-conflict error received a narrow prompt clarification, without manufacturing a new quality score. [Evaluation methodology and limits](docs/evaluation.md) · [Live retrieval artifact](docs/retrieval-evaluation-gemini-live.json) · [Verification evidence](docs/verification.md).

### Real external execution evidence

An earlier exact-payload approval created incident coordination issue **#1** in the separate private operations repository. A fresh read-only check confirms it remains open, with the same title, body hash, issue ID and one action marker. That repository contains only a minimal README in its Code tab; OpsPilot creates **issues**, not source files. The hosted simulation does not create another issue. [Sanitized GitHub readback](docs/evidence/github-readback.json) · [Recorded creation receipt](docs/github-execution-verified.json).

![Earlier privately approved real GitHub issue receipt; historical evidence, separate from the hosted deterministic simulation](docs/images/real-github-receipt.jpg)

## Run without API credentials — Windows PowerShell

Python 3.11 or 3.12; execute from the cloned repository root.

```powershell
git clone https://github.com/siddeshagrawal/opspilot-source.git
Set-Location opspilot-source
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.lock
Copy-Item .env.example .env
$env:APP_AUTH_TOKEN = [guid]::NewGuid().ToString('N')
$env:DEPLOYMENT_MODE = 'local'
$env:OPSPILOT_MODE = 'deterministic'
$env:EXECUTION_MODE = 'dry_run'
$env:ZERO_API_SPEND = 'true'
.\.venv\Scripts\python.exe -m scripts.launch --mode demo
```

Open `http://127.0.0.1:8501`. This **localhost-only operator demo** uses explicit deterministic agents/test embeddings and creates no external issue. Do not tunnel local mode. Choose **New Incident → Clarification and reapproval demo → Load editable scenario → Generate evidence-backed response**. Answer the actual questions, inspect evidence/review, request changes and approve the labeled simulation. The launcher prepares isolated `data-frontend-demo`; it contains no preloaded live history. Ctrl+C stops it.

The Docker route below needs no host Python. Follow your device's normal software-approval process if local execution is restricted; do not bypass device security policies.

## Docker: authenticated offline demo and persistent volume

Docker Desktop must be running. No host Python or API credentials are needed for these PowerShell commands:

```powershell
docker build -t opspilot:submission .
$deployPath = (Resolve-Path .\deploy).Path
docker run --rm --network none --mount "type=bind,source=$deployPath,target=/app/deploy" opspilot:submission python -m scripts.make_hosted_env
docker volume create opspilot-demo
docker run --rm --network none --env-file .\deploy\hosted.env.local --mount source=opspilot-demo,target=/var/lib/opspilot opspilot:submission python -m opspilot.knowledge.cli ingest --mode deterministic
docker run -d --name opspilot-demo --env-file .\deploy\hosted.env.local --mount source=opspilot-demo,target=/var/lib/opspilot -p 127.0.0.1:8501:8501 opspilot:submission
docker inspect opspilot-demo --format '{{.State.Health.Status}}'
```

The helper generates four secrets into ignored `deploy/hosted.env.local` and refuses overwrite. Open it privately in Notepad; use the operator/reviewer **login password**, never share backend tokens. Default hosted template is deterministic/dry-run. If 8501 is occupied, map `127.0.0.1:8502:8501` instead. No backend port is published.

```powershell
docker stop --time 200 opspilot-demo
docker start opspilot-demo
```

The named volume survives container removal. Never delete it during a demonstration. [Deployment and stopped backup/restore](docs/deployment.md).

## Optional free-tier Gemini and GitHub

Set secrets privately in ignored `.env`. Configure chat and embeddings independently: `CHAT_PROVIDER=gemini`, `EMBEDDING_PROVIDER=gemini`, `GEMINI_API_KEY`, `GEMINI_MODEL=gemini-3.5-flash-lite`, `GEMINI_EMBEDDING_MODEL=gemini-embedding-001`, dimensions `768`. Set `GEMINI_FREE_TIER_CONFIRMED=true` only after verifying account/model free quota and disabled paid billing. Retain zero spend, dry-run and bounded limits. [Provider setup](docs/free-ai-setup.md).

```powershell
# These commands make actual provider requests; perform only after free-tier setup:
.\.venv\Scripts\python.exe -m opspilot.knowledge.cli ingest --mode live
.\.venv\Scripts\python.exe -m scripts.launch --mode live
```

Use CLI help for evaluation/path overrides; do not re-ingest an existing live index unnecessarily. GitHub additionally requires a dedicated repository, suitable fine-grained Issues permission, `GITHUB_TOKEN`, `GITHUB_OWNER`, `GITHUB_REPO` and explicit launcher `--execution-mode github`. Inspect and personally approve the exact effective payload before a real write. Source-publication authentication is separate from the narrow incident token. [GitHub integration](docs/github-execution.md).

## Tests, repository map and trade-offs

```powershell
$env:PYTEST_DISABLE_PLUGIN_AUTOLOAD = '1'
.\.venv\Scripts\python.exe -m pytest -q
# Focused final-change groups:
.\.venv\Scripts\python.exe -m pytest tests/test_release_rendering.py tests/test_github_execution.py tests/test_interactions.py -q
```

Recorded tests disable optional third-party plugin autoload, not safety assertions. They use temporary storage/deterministic agents/mocked transport. [Verification scope](docs/verification.md).

| Location | Responsibility |
|---|---|
| `opspilot/api.py`, `config.py`, `schemas.py` | HTTP/configuration/typed boundaries |
| `opspilot/workflow/`, `agents/` | StateGraph, nodes, interrupts, routing and structured role prompts |
| `opspilot/knowledge/` | Ingestion, providers, hybrid index, lanes and grounding |
| `opspilot/services/` | Runner, persistence, authorization, execution and GitHub |
| `opspilot/frontend/` | Five-view Streamlit command centre |
| `knowledge_base/corpus/`, `evals/`, `tests/` | Fictional corpus, fixed evaluations and offline tests |
| `scripts/`, `deploy/`, `docs/` | Launch/evaluation/backup tools, safe templates and evidence |

SQLite and a serial runner avoid deadline-unfriendly infrastructure but limit concurrency to one instance. Streamlit favors a complete working surface over a stateless SPA. Small synthetic datasets do not prove enterprise retrieval quality; source checks do not prove entailment; injection detection is incomplete. Free-tier quotas, provider failures and laptop uptime remain limits. Shared roles are not SSO/multi-tenancy. Closure and ticket state are not production telemetry. No cloud SLO or production certification is claimed.

## Attribution, license and AI assistance

Exact dependencies are in `requirements.lock`; direct requirements are in `pyproject.toml`. Third-party packages retain their licenses. [Attribution and license decision](docs/third-party-attribution.md).

No project license has been selected; no permission grant should be inferred. Third-party components retain their own licenses.

OpenAI Codex assisted implementation, debugging, tests and documentation under developer direction. Actual zero-spend runtime reasoning used Gemini; deterministic testing is labeled. Preserved OpenAI integration code does not imply paid/OpenAI inference in verification. The corpus is fictional, not employer material.

## Source release

This repository is the curated competition release snapshot. Complete application source, tests, fictional corpus and reproducible evidence are included. The full development archive and original release tags are preserved separately; its history has not been imported into this release. Final link updates do not change the hosted demonstration's read-only safety boundaries.
