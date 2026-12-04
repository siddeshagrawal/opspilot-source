# Verification scope

Evidence is separated into engineering tests, measured live AI quality and external execution. Installed dependencies and screenshots alone are not proof that a capability works.

| Evidence | Actual result | Scope |
|---|---|---|
| Full regression | 200 passed in559.95s | Offline deterministic/mocked suite |
| Subsequent rendering/interaction/execution groups | 49 passed in230.80s | Overlap possible; not249 distinct tests |
| Final public display checks | 3 passed in68.75s | UI journey, lifecycle/reviewer controls and clarification/reapproval |
| Final reviewer/session checks | 9 passed in29.18s | Eight forged-role write denials and hosted signed-session validation |
| Reviewer bootstrap guards | 12 passed in1.40s | Mode/credential/storage restrictions and symlink rejection |
| Clean-source checks | Restart/single execution and authenticated API passed | Network disabled; corrected inherited harness settings documented privately |
| Public HTTPS | Fresh login wall, rejected invalid/operator impersonation, successful reviewer login | Read-only synthetic hosted data |
| Public transport | HTTP101, four pong replies over63.29s | Separate credential-free WebSocket probe |
| Browser continuity |705 seconds across four authenticated views | Observed sustained session; reload still requires re-login |
| Cloud persistence | Same native-approval workflow after restart | UID10001, dedicated volume, no duplicate execution |

The frozen retrieval benchmark and agent-quality scope are described in [evaluation.md](evaluation.md). Two enhanced Gemini workflows completed with simulated execution, including bounded recovery after two distinct503 errors; this is not a population success-rate estimate. A security-assessor conflict error and earlier400/schema experiment remain limitations, not erased successes.

Earlier real GitHub creation recorded HTTP201. A fresh GET confirms issue#1, its ID, exact title/body hash and one action marker. [Readback evidence](evidence/github-readback.json). The operations repository is private and intentionally contains little source code; issues are separate from the Code tab.

No new live inference, paid calls or real issues were needed for public qualification. Hosted example decisions are automated deterministic fixtures, not real human approvals. A small dataset, prototype role model and single-instance SQLite do not establish production readiness. [Evidence index](evidence/index.md).

## Final guest presentation checks

Focused offline Linux verification: 24 passed in 24.54 seconds (11 new guest checks, 12 bootstrap checks and the existing local operator workflow journey). Guest configuration fails closed; forged role receipts fail; reviewer and operator bearer writes both receive 403 in public guest mode. The previous 200-test full regression result remains a separate historical run. No new inference or GitHub issue was required.


Final public-cloud checks: four direct scenario entries; fresh guest entry; mobile 390px layout without horizontal overflow; refresh restored saved workflow access. WebSocket HTTP101, four pongs over63.81s. Public POST405; private reviewer/operator/forged-role writes403; four workflows and one simulated receipt unchanged. See [sanitized measurements](evidence/public-cloud-guest.json). Resource usage consumed free grant credit, not a new paid subscription. A transient unavailable page occurred during container replacement; no uninterrupted-availability claim is made.
