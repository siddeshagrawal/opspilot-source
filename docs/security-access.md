# Authorization and safety boundaries

Hosted sign-in passwords are separate from backend bearer tokens. A server-signed, expiring session receipt identifies the role; browser-selected labels and role headers do not grant authority. The backend independently authenticates every protected request. The reviewer role permits GET only. Workflow submission, decisions, clarification, retries, reconciliation, issue sync and local task writes require operator authority.

The isolated public demo uses **one-click guest reviewer entry**. `PUBLIC_GUEST_DEMO=true` is a server-side setting restricted to hosted, deterministic, dry-run, zero-spend mode and `/var/lib/opspilot` synthetic storage. Provider, GitHub and tracing credentials are forbidden. Frontend API clients are forcibly reviewer-only; the backend denies every protected write even with an operator token in this mode. Client roles, headers and modified receipts cannot grant operator access. No operator login form is exposed. Existing private/local authentication is unchanged when this flag is false. This is public synthetic browsing, not individual SSO or a confidential-data service.

The frontend is the only publicly mapped port. FastAPI binds loopback. Public workflow URLs return frontend HTML rather than private API data; public POST attempts are denied. CORS/XSRF stay enabled. Private hosted reload may require sign-in; public guest reload returns to Explore Demo. Authentication is held in Streamlit session state; durable workflow state is separate.

## Execution authority

Canonical action hashing binds the exact effective payload, destination and execution mode. Generation/context binding invalidates stale decisions after changes. The execution node and service independently require acceptable review, policy/evidence integrity and matching approval. Neither a model verdict nor a direct executor invocation supplies authority. Reviewer-only sessions cannot authorize actions.

GitHub uses a fixed trusted origin and configured repository allowlist. Durable intent precedes issue creation. Approved unique markers support reconciliation via repository issue listing. Safe reads have bounded retries; ambiguous non-idempotent POST outcomes are not blindly retried. Unknown results remain explicit and can require operator review. Cross-system exactly-once execution is not claimed.

## Evidence and model boundaries

Retrieved text is untrusted. Canonical citation membership, quotes, policy coverage and index snapshot checks are enforced programmatically. Binding policy outranks history. Instruction-pattern quarantine is heuristic defense in depth; it is not complete prompt-injection protection. Provenance/quotes do not prove entailment, and independent model assessments can misjudge support or conflict.

Persistent request budgets, pacing, token reservations, timeouts and bounded retries constrain optional free-tier inference. They cannot audit billing or know another client's usage. Missing token usage stays unknown; failures never switch silently to paid providers or fake answers. Zero-spend mode prohibits OpenAI inference.

Logs/events record identifiers, lifecycle status, duration, sanitized failure categories and provider-reported usage. Credentials, runtime env files, databases, indexes, backups and raw diagnostic logs stay outside Git. The public example corpus contains no employer data. Shared-role authentication lacks individual identity, an account-lockout UI and enterprise access auditing; the demo must not host sensitive incidents.
