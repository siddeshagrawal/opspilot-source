# Agentic hybrid retrieval

Live verification found a narrow reformulation could lose required binding sections.
Hybrid policy retrieval now supplements missing required sections using exact metadata-filtered FTS
queries, with recorded query/chunk provenance. This introduces no model requests and does not change
the frozen semantic/keyword/hybrid retrieval benchmark implementation. The existing context cap and
independent sufficiency decision still apply. Planning receives only assessed relevant sources; invalid
citations are still rejected. Live planning consistency remains a release limitation, not a measured
retrieval-quality improvement claim. See `milestone7a-live-summary.json`.

## Source format and ingestion

All sources are UTF-8 Markdown or text with a simple `---` header containing `document_id`, `title`,
`document_type` (`policy`, `runbook`, `historical`), `version`, and ISO `effective_date`.
Every Markdown heading must carry a stable `{#section-id}`. Future-effective, incomplete, duplicate-ID
and empty documents are rejected before changing the index. This intentionally supports a narrow
metadata format, not arbitrary YAML. Keep documents under the configured trusted corpus directory.

Heading-aware chunking packs whole paragraphs up to 1,600 characters. Whole trailing paragraphs up to
160 characters overlap when they fit; exceptionally long paragraphs use word boundaries with bounded overlap.
Sections never merge. IDs combine document ID, section ID, ordinal and a hash of content plus metadata.
Versions, paths and changed clauses therefore invalidate the corresponding IDs.

Ingestion parses everything first, durably marks the index unready, then reconciles Chroma and SQLite.
Changed/new chunks are embedded in batches of at most 32. Identical content/metadata reuses vectors.
Removed/old IDs are deleted from Chroma and the transactional FTS/chunk snapshot is replaced.
A manifest fingerprint and ready marker guard the resulting snapshot. Retrieval checks vector IDs,
content hashes/text, FTS contents and manifest consistency. Interrupted or inconsistent ingestion
fails closed. Re-running `ingest` reconciles both stores; `--rebuild` deliberately reembeds every chunk.
Empty directories are refused to prevent accidental total corpus deletion.

## Providers and persistence

`OPSPILOT_MODE=live` uses `OPENAI_EMBEDDING_MODEL` and `OPENAI_EMBEDDING_DIMENSIONS` through
LangChain OpenAI, with configured timeout and two provider retries. Provider failure propagates;
there is no deterministic fallback. Deterministic mode uses 256-dimensional hashed lexical vectors,
which exercise ranking/storage but do not provide learned semantic retrieval.

Each provider/model/dimension identity has a separate hashed directory under `OPSPILOT_INDEX_DIR`
(default `OPSPILOT_DATA_DIR/knowledge`). Each contains `keyword.db` and Chroma's persistent files.
Chroma telemetry is disabled; supplied embeddings avoid its default model download. No database server,
Kubernetes service or other infrastructure is used; some such packages are Chroma transitive dependencies.
Chroma has no public client close method in this integration; its native resources live until process exit.

Run ingestion with the backend stopped. The supported deployment remains one process/worker.
A process-wide index lock and SQLite write reservations serialize supported reads/writes. There is no
online multi-process corpus-management guarantee. Back up the complete data directory while stopped.

## Retrieval and Knowledge Agent

Semantic retrieval queries Chroma cosine vectors; keyword retrieval uses SQLite FTS5 BM25. Literal
Unicode word tokens are quoted and joined with OR, so punctuation and user FTS operators cannot become
query syntax. Empty/punctuation-only input returns no hits. Filters support document ID/type/version/section.
Hybrid mode fuses bounded candidate rankings using RRF with k=60, deduplicated by chunk ID and stable tie ordering.
RRF scores are ranking values, never calibrated probabilities. Context contains exact full chunks, not fabricated snippets.

The graph generates at most three queries, retrieves, and separately assesses evidence. Among retrieved hits,
mandatory policy sections are prioritized before the 12-chunk/character context cap. No policy source is injected
without retrieval. The assessor can request one reformulation: two rounds/six query invocations maximum.
Each retrieval event records queries, mode, chunk IDs, round and duration without repeating document text.
Agent events record provider token counts only when available. The embedding API wrapper does not expose usage
metadata here, so embedding tokens/costs are not estimated or fabricated.

Current ticket fields, ticket evidence rules, change authorization, ownership and severity policy sections
are required regardless of the LLM's sufficiency claim. Security requests additionally require restricted-queue
policy evidence. Missing required evidence, unresolved conflicts or an unsupported incident category cause blocking.
The deterministic assessor checks policy coverage; only a separately tested live assessor can establish semantic relevance.

## Grounding and authorization

Plans preserve `steps` and add a matching `grounded_steps` entry for each recommendation. Action citations are
part of the canonical action payload/hash. Citation IDs must exist in the retrieved, assessor-relevant set;
source paths and exact excerpts must match it. The risk reviewer sees the original evidence independently
and must cite binding action policies before acceptance. Runbooks/history cannot satisfy mandatory-policy gates.

Critical code checks enforce ticket fields, incident service/severity consistency, baseline ownership, approved
action kind/target and security queue restrictions. Reported mandatory violations force revision even if the LLM
says acceptable. At two unresolved planning revisions, execution blocks. These checks encode this synthetic
policy baseline; arbitrary policy changes still need code review. Provenance validation does not prove semantic entailment.

Before resuming and again in graph execution, the evidence snapshot is checked against the current index.
Any index fingerprint change requires a new workflow, plan and approval. Human approval remains native LangGraph
interrupt/resume, payload-bound and independently checked by execution. Existing local ledger uniqueness is preserved.

## Checkpoint compatibility

GitHub-capable workflows carry `schema_version=3`. Version-1/2 workflows remain inspectable and are never deleted,
but decisions against them return 409 with an explicit legacy-checkpoint message. Start a new workflow after
ingestion; there is no automatic semantic migration of old approvals. To isolate development, set a different
`OPSPILOT_DATA_DIR` while retaining the old directory. Never delete a database as an implicit migration.

## Evaluation

`evals/retrieval.json` fixes 12 answerable and three unsupported queries with expected document/section IDs
before execution. Recall@5 is the fraction of expected sections present in five retrieved chunks;
MRR@5 uses the first relevant chunk. Multiple chunks from the same section cannot inflate recall.
The JSON output records per-query ranks, provider identity, corpus fingerprint and dataset SHA-256.

Unsupported queries are reported separately: raw nonempty retrieval and a simple two-content-token overlap
abstention baseline. That baseline is not the Knowledge Agent and not a calibrated answerability classifier.
Vector search can always return irrelevant neighbours; do not treat retrieval hits as permission to execute.
Deterministic results validate plumbing only. Repeat evaluation with live embeddings before judging semantic quality.

References: [Chroma query API](https://docs.trychroma.com/docs/querying-collections/query-and-get),
[SQLite FTS5](https://www.sqlite.org/fts5.html),
[OpenAI embedding integration](https://reference.langchain.com/python/langchain-openai/embeddings/base/OpenAIEmbeddings).
# Evidence intelligence

The existing Knowledge Agent generates up to three bounded queries. Filtered retrieval lanes reuse
those queries for binding policies, technical runbooks and relevant historical incidents. Semantic-only
and keyword-only retain their explicit modes; hybrid may choose keyword for policy identifiers/history.
Each lane uses the existing Chroma/FTS5 retrieval implementation. Stable chunk IDs are deduplicated with
RRF, required policy sections take priority, and consolidated context remains bounded. RRF is a ranking
score, never a confidence probability. `EVIDENCE_LANES=false` retains the previous retrieval path.

Lanes run serially: the existing graph/index locks and SQLite ingestion transaction already serialize
the shared index, and parallel model calls would consume quota without a demonstrated benefit. Lane
queries, modes, filters, chunk IDs and quarantined IDs are persisted in workflow state/events.

Programmatic checks validate actual retrieved IDs, source text/index provenance, required policy
sections, exact supporting quotes and complete step-to-claim mappings. New asynchronous workflows
require these assessments again at the independent execution gate. Older checkpoints retain their
existing contract. The existing reviewer supplies structured semantic support decisions without an
additional model call. An unsupported or uncertain recommendation requires revision/blocking.

Conflicting versions of the same binding section are flagged; complementary chunks from one version
are allowed. Semantic contradictions remain model-assessed. Historical/advisory sources cannot satisfy
mandatory policy coverage. Heuristic instruction quarantine supplements untrusted-content prompts and
independent authorization gates; it does not guarantee complete prompt-injection or entailment detection.

The separate frozen dataset `evals/heldout-evidence-v1.json` has ten scenarios with a recorded SHA-256.
Run `.\.venv\Scripts\python.exe scripts/evaluate_evidence.py` for deterministic/adversarial routing and
eligibility verification. Provenance, coverage and fixture support are reported separately; missing
evidence is not counted as successful provenance. These are engineering checks, not measured live LLM
quality. The existing 15-query live retrieval benchmark remains unchanged; no superiority claim is made.
