# Engineering decisions and source map

| Decision | Implementation | Trade-off |
|---|---|---|
| Explicit structured roles | `agents/`, `services/llm.py`, `schemas.py` | Distinct responsibilities and validated contracts; serial calls add latency |
| Durable graph plus application ledger | `workflow/graph.py`, `services/persistence.py` | Native checkpoint/resume with independent job/action records; single-instance coordination required |
| Small durable runner | `services/runner.py` | Atomic claims, lease and bounded recovery without a queue server; no distributed scale claim |
| Hybrid retrieval | `knowledge/index.py`, `ingestion.py`, `embeddings.py` | Chroma semantic + FTS5 BM25/RRF; rank scores are not probabilities |
| Evidence lanes and support | `knowledge/lanes.py`, `grounding.py` | Policy precedence, coverage, citations/quotes and integrity; semantic entailment remains uncertain |
| Canonical effective actions | `services/actions.py` | Application-owned rendering before approval, no post-approval LLM rewriting |
| Independent execution gate | `services/execution.py` | Approval/context/index checks and durable intent; model acceptance alone cannot execute |
| Narrow HTTP tool | `services/github.py` | Allowlisted fixed-origin issue creation and safe-read reconciliation; no arbitrary HTTP actions |
| Server-side role boundary | `api.py`, `services/access.py`, frontend client | Reviewer GET-only backend enforcement; shared roles are simpler than SSO but less expressive |
| Linux reviewer bootstrap | `scripts/reviewer_start.py` | Dedicated-volume ownership repair then privilege drop; no inference credentials in public service |

SQLite and a serial runner minimize infrastructure while retaining observable failure semantics. Streamlit favors a complete operations surface over a stateless SPA. Compact graph state avoids accumulating conversation transcripts. Provider/model/dimension identities and dirty-manifest checks isolate indexes and fail closed on partial ingestion. Structured output compatibility is tested through actual live workflows; deterministic test doubles remain explicit.

Production limits include free-provider availability, small synthetic datasets, shared-role authorization and local persistence concurrency. No infrastructure remediation, enterprise SLO, distributed exactly-once guarantee or semantic-entailment proof is claimed. [Architecture](architecture.md) · [Evaluation](evaluation.md) · [Security](security-access.md).
