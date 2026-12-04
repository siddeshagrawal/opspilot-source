# Synthetic operational knowledge

`corpus/` contains twelve fictional Northstar Cloud documents and twenty-four heading sections.
Policies bind, runbooks advise and historical examples never authorize action. Every document has
stable front-matter metadata and explicit `{#section-id}` heading markers. All examples are synthetic.

Only `corpus/` is ingested by default; this README is not an operational source.
Markdown and plain text require the same metadata header. See `docs/rag.md` for ingestion and recovery.
Never treat user-supplied incident claims or model-generated citation IDs as retrieved evidence.
