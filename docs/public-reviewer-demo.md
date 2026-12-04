# Public reviewer demonstration

**https://opspilot-reviewer-production.up.railway.app**

Select **Explore Demo** on the branded landing page. No account registration, email allowlist or owner contact is needed. No guest password or operator sign-in is exposed. Operator login passwords, bearer tokens, provider keys and Railway administration remain private.

## Two-minute guided tour

1. Select **Explore Demo**, then a scenario card. The overview labels this environment **deterministic**, **dry-run** and **reviewer**.
2. Open **Workflow Workspace** and choose **DETERMINISTIC DEMO: Clarification, revision and simulated receipt**. Inspect recorded agent stages, exact evidence, response plan and independent risk review.
3. Expand clarification/revision history. The fixture exercised native interrupts, answers, a requested change and a new decision generation. Every fixture decision is explicitly marked **automated deterministic example**, not a real person's approval or live model reasoning.
4. Read the **SIMULATED** receipt and local lifecycle. No GitHub issue or infrastructure remediation happened. The original pending proposal remains separately paused at native approval; visitors cannot approve it.
5. Inspect the rejected database proposal and security-blocked example. They have no execution record.
6. Open Knowledge Base: this hosted index uses **deterministic test embeddings**, not learned semantic retrieval. Open Evaluations for **separately labeled historical Gemini semantic/reasoning and real GitHub evidence**. Those measurements are preserved artifacts, not newly running inference.

The four fictional examples occupy their own cloud volume. No personal runtime histories, provider keys or real incident credentials were copied. Fixture population used the existing authenticated deterministic workflow, clarification, revision and dry-run interfaces. It did not bypass graph approval hashing, review or execution gates. The single simulated receipt is an example action, not evidence of a real human authorization.

## Browser and security behavior

- Fresh browser access shows the product landing page. One-click reviewer entry permits inspection only. Backend authorization enforces GET-only access; hidden controls are supplementary.
- The HTTPS endpoint forwards only Streamlit port 8501. `/health`, `/workflows`, `/docs` and `/openapi.json` on the public hostname return the frontend HTML, **not FastAPI JSON or Swagger**. Public POST attempts return 405; reviewer writes against the private API return 403.
- Streamlit WebSocket transport was measured with HTTP101 and four ping/pong exchanges over 63.81 seconds. Browser interaction and refresh are checked separately.
- **A browser reload returns to the landing page; select Explore Demo again.** This is the existing session-state authentication model. Saved workflows remain on disk and reappear after guest entry; no persistent browser-login claim is made. Use the app's Refresh control to reload workflow state within a session.
- Operator login is not offered in this public configuration. All protected backend writes are disabled, even with a valid operator token. Private operator deployments keep their existing authentication.

## Free hosting availability

The actual account was verified on Free with $5 monthly included usage, no payment method, and stop-at-credit behavior. The demo is one resource-capped service with one 500 MB volume; AssetSphere remains offline and unchanged. No paid plan, card, live inference or real write is enabled.

Railway Free services can sleep when idle. The first request may require waiting for cold startup and selecting Explore Demo. Open WebSockets can keep a service awake, so close unused tabs. Persistent storage survives tested service restarts. Availability is **best effort**, bounded by shared free credit, resource caps and provider policy. If credit runs out, the service stops rather than charging an unconfigured payment method. Saved source/evidence remains available independently of the hosted service.

Guest entry allows anyone to view only this synthetic demonstration. Do not place confidential data here. This is not a write-enabled shared sandbox; no new visitor write privileges are provided.
