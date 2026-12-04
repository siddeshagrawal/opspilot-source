# Optional Gemini provider setup

The credential-free demonstration uses explicit deterministic agents/test embeddings. Live Gemini is optional and requires your own eligible account. Never paste keys into chat, source or screenshots. Store them privately in ignored `.env` or runtime secrets.

1. Open Google AI Studio, select the intended project, and verify its billing tier and actual model quota. Set `GEMINI_FREE_TIER_CONFIRMED=true` only after confirming Free eligibility and disabled paid billing.
2. Configure `CHAT_PROVIDER=gemini`, `EMBEDDING_PROVIDER=gemini`, `GEMINI_API_KEY`, `GEMINI_MODEL=gemini-3.5-flash-lite`, `GEMINI_EMBEDDING_MODEL=gemini-embedding-001`, `GEMINI_EMBEDDING_DIMENSIONS=768`. These identities were actually verified for the recorded project; availability/quota may differ by account and time.
3. Retain `ZERO_API_SPEND=true`, `EXECUTION_MODE=dry_run`, configured timeouts, bounded retry/request/token limits and isolated persistent storage. Do not assume local counters can determine billing eligibility or account-wide quota usage.
4. Ingest explicitly with `python -m opspilot.knowledge.cli ingest --mode live`; launch with `python -m scripts.launch --mode live`. Both can make real provider requests. Inspect `--help` and `.env.example` for options. Do not re-ingest unchanged content unnecessarily.

Chat and embeddings can be configured independently. Index identity includes provider, model and dimensions; mismatches fail closed. Live provider failure never silently switches to deterministic output or a paid fallback. Zero-spend mode blocks OpenAI inference while preserving its optional integration code.

Respect rate limits and daily caps. A503 can require a bounded eligible recovery from saved state; do not repeatedly submit a new incident. Unknown usage remains unknown. Live evaluation quality and deterministic test mechanics are documented separately in [evaluation.md](evaluation.md). The public hosted reviewer deployment has no AI key and does not run these commands.
