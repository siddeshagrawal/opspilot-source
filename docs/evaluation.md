# Evaluation methodology and results

Fixed datasets and expected outcomes are defined before execution. Engineering safety tests, deterministic retrieval mechanics and live model quality are reported separately. Opening the frontend evaluation page reads saved artifacts; it makes no model calls.

## Retrieval

`evals/retrieval.json` contains15 prompts:12 answerable, three unsupported. Expected document/section IDs are curated. Recall@5 measures recovered expected sources; MRR@5 measures the reciprocal rank of the first relevant source. Modes share the same persistent corpus and genuine Gemini embedding identity `gemini:gemini-embedding-001:768:retrieval-l2-v1`.

| Mode | Recall@5 | MRR@5 |
|---|---:|---:|
| Semantic |0.972222|1.000000|
| Keyword |0.888889|0.833333|
| Hybrid |0.972222|0.891667|

Hybrid superiority is not claimed. Unsupported handling includes a lexical abstention baseline; semantic neighbors can still be returned for unsupported requests. Latency includes quota pacing. Deterministic lexical embeddings test mechanics and do not establish learned semantic quality. The raw live artifact SHA256 is `cd3a9ea780007dc514ee7734d7e7631bfe9a0d54ff93a8361100c26e9b331bb2`.

## Agents and policy

`evals/agents.json` fixes six scenarios. Live classification passed6/6. The earlier full-workflow sample was one scenario across two attempts, with desired approval routing1/2; the first failure remains included. Severity correctness and semantic entailment were not independently scored across all scenarios. Deterministic routing/preapproval checks passed6/6; applicable provenance and policy checks4/4 include application gates, not model quality alone.

`evals/heldout-evidence-v1.json` freezes10 deterministic/adversarial scenarios (SHA256 `26c1f727b1149b5b39c4bffb6fda96e21c860d8882495711788a8213097e3c4a`). Saved checks passed10/10 for routing, eligibility and no-execution behavior. This is not a live reliability score. Two enhanced real Gemini workflows later completed, including clarification/revision and two explicit recoveries after distinct HTTP503 failures. A security-assessor false conflict and earlier HTTP400 compatibility experiment remain documented limitations.

## Reproduce

Run the offline setup in README, then use `python -m opspilot.knowledge.cli evaluate --mode deterministic`, `python -m scripts.evaluate_agents --help` and `python -m scripts.evaluate_evidence --help`. CLI defaults and output paths are visible in those tools. Live ingestion/evaluation requires explicit free-tier credentials, quotas and isolated learned indexes; it consumes provider requests and is not part of the credential-free demo. No paid verification is required to inspect saved evidence.

Some raw artifacts retain their original stable filenames for runtime/test compatibility. They are measurements and source evidence, not narration or internal preparation notes. [Evidence index](evidence/index.md) · [Verification](verification.md).
