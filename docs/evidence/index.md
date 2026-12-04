# Evidence index and provenance

| Artifact | What it establishes | Important limit |
|---|---|---|
| `../retrieval-evaluation-gemini-live.json` | Fixed15-query genuine learned embedding retrieval results | Small synthetic corpus; unsupported baseline is lexical |
| `../retrieval-evaluation-deterministic.json` | Offline retrieval mechanics | Not semantic quality |
| `../agent-evaluation-live.json` | Six live classifications and two attempts at one earlier full workflow | Not six live complete workflows |
| `../agent-evaluation-deterministic.json` | Programmatic routing, provenance and policy checks | Test doubles, not live model judgment |
| `../live-workflow-4a.json`, `../live-workflow-4a-initial-blocked.json` | Original measured live sample and its retained failure | Stable filenames used by evaluator compatibility |
| `../live-workflow-github-completed.json` | Persisted real GitHub workflow/approval/result state | Historical owner-approved action; private tracker |
| `../github-execution-verified.json` | Recorded HTTP201 creation plus earlier exact-payload readback | Not a cross-system exactly-once guarantee |
| `github-readback.json` | Fresh GET confirms issue#1 and unchanged body hash/marker | No new issue created |
| `regression.json`, `targeted.json` | Actual200 full-suite/49 subsequent focused results | Groups can overlap |
| `enhanced-live-workflows.json` | Two enhanced live completions and retained failure/recovery scope | Small sample; simulated external execution |
| `linux-runtime.json` | Actual Linux checkpoint reconstruction, duplicate/role checks and persistence/restore | Offline deterministic container, not cloud SLO certification |
| `durable-runner.json` | Accepted asynchronous jobs, persisted progress and recovery behavior | Delayed deterministic agents |
| `clarification-revision.json` | Actual HTTP clarification/revision and generation-bound decisions across restart | Deterministic workflow mechanics |
| `lifecycle.json` | Read-only issue observation, local coordination and reviewer denial | Mocked GitHub, no real issue sync claim |
| `provider-usage.json` |20 chat/4 embedding attempts,51,351 reported tokens and six requests with unknown usage | Historical Gemini accounting, not current hosted activity |
| `../heldout-deterministic-7a.json` | Frozen10-scenario adversarial checks | Not live quality |

Some original JSON names remain stable because the frontend and reproducible evaluators read them directly. These are technical measurements, not internal narration. `milestone4-verification.json`, `gemini-live-summary.json` and `frontend-final-verification.json` supply historical token/latency/test context for the Evaluations page. They are historical snapshots; current execution truth comes from the ledger and newer readback, not an old pending-status field.

The cloud overview image is an actual deterministic hosted capture. The recorded-agent-history image is an actual earlier Gemini workflow capture with simulated execution. No active reasoning or real execution was painted into screenshots. Native approval, revision and local fixture decisions are distinctly labeled.

[Evaluation methodology](../evaluation.md) · [Engineering verification](../verification.md) · [User guide](../user-guide.md).
