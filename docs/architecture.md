# Architecture

OpsPilot separates model reasoning, durable orchestration and execution authority. The supported deployment is one Python container, one backend worker and one serial durable runner. Streamlit is the authenticated presentation layer; FastAPI owns authorization and workflow operations.

The public synthetic deployment adds a server-configured guest landing gate: signed reviewer session → reviewer-only loopback API client → backend GET-only authorization. Even operator-token writes are disabled there. The private deployment retains ordinary authentication. No provider credentials or original histories are mounted in the guest service.

```mermaid
flowchart TD
  UI[Authenticated Streamlit] --> API[Private FastAPI: scoped bearer authorization]
  API --> Jobs[SQLite job ledger: atomic claims and single-instance lease]
  Jobs --> Intake[Intake: classify and identify material unknowns]
  Intake -->|unknowns| Clarify[Native clarification interrupt]
  Clarify -->|unverified user facts| Intake
  Intake --> Query[Knowledge: focused query generation]
  Query --> Retrieval[Chroma semantic + FTS5 BM25 + RRF]
  Retrieval --> Assess[Evidence relevance and sufficiency assessment]
  Assess -->|one bounded retry| Query
  Assess -->|sufficient| Plan[Planning: grounded recommendations]
  Plan --> Binding[Application-owned payload rendering and hash in planning]
  Binding --> Review[Independent risk and claim-support review]
  Review -->|maximum two revisions| Plan
  Review -->|acceptable| Prepare[Eligibility check and decision preparation]
  Prepare --> Approval[Native exact-payload approval interrupt]
  Approval -->|human-requested plan changes| Plan
  Approval -->|evidence changes| Query
  Approval -->|fact changes| Intake
  Approval -->|approved| Gate[Independent authorization and evidence-integrity gate]
  Gate --> Intent[Persistent execution intent and unique action marker]
  Intent --> Exec[Explicit dry-run or allowlisted GitHub issue]
  Exec --> Report[Accurate result and local lifecycle]
  Approval -->|rejected| Report
  Assess -->|insufficient| Block[Blocked report: no execution]
  Review -->|blocked or revision limit| Block
  Jobs --- Disk[Application SQLite + LangGraph checkpoints + Chroma/FTS]
```

`opspilot/workflow/graph.py` builds the actual StateGraph. Its core nodes are intake, clarification, knowledge_query, retrieval, evidence_assessment, planning, reviewing, prepare_approval, approval, execute and reporting. Planning validates and renders/hashes the effective action before independent review. The prepare_approval node checks eligibility and preserves revision records without rewriting the payload; execution independently verifies the reviewed state and approval. Facts/evidence/plan revisions increment the decision generation and invalidate prior approval. Historical approved payloads are not rewritten.

## Responsibilities and trust

| Component | Responsibility |
|---|---|
| Intake | Typed classification; bounded requests for material unknown facts |
| Knowledge query / assessment | Focused retrieval questions; relevance, sufficiency and conflicts |
| Planner | Actionable recommendations with evidence IDs and explicit assumptions |
| Risk reviewer | Independent mandatory-policy and per-step support findings |
| Application gates | Citation membership, quote provenance, required policy coverage, loop bounds, approval hashes and authorization |
| Executor | One supported external action, durable intent and outcome reconciliation |

Agent roles are serial structured calls with distinct prompts/contracts, not an unbounded swarm. Retrieved text is untrusted data. Binding policies outrank advisory runbooks and historical incidents. Exact citations prove provenance, not semantic entailment; support assessment still relies on a model and can be wrong.

## Durability and deployment

Workflow ID is the LangGraph thread ID. Disk SqliteSaver checkpoints and native interrupt/Command resume survive process reconstruction. The application database separately stores workflow projections, jobs, events, approvals, attempts and the execution ledger. A serial runner, atomic claims and an OS-held lease define the single-instance concurrency contract. No distributed exactly-once guarantee spans SQLite and GitHub.

The hosted public reviewer deployment is deterministic and dry-run with a dedicated volume and no AI/GitHub credentials. A deployment-only bootstrap initializes test embeddings and synthetic history, drops to UID10001 and preserves existing records on restart. The product's optional live providers and real GitHub adapter remain independently configurable for private operator use. [Security](security-access.md) · [Deployment](deployment.md) · [Engineering decisions](engineering.md).
