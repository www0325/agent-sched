# E4 predictions (written before E4 runs)

- Written at: 2026-12-19 (after fixed-rules.md; before any E4 case execution).
- Fixed environment reused: DSH 0.2.0-rc.2, isolated `dsh-home`, `prepatch`/`postpatch` profiles from E3, E4 copy of fixture plugin with model stand-in; all real components (dsh-acp, dsh-tools, ApprovalService, JSONL persistence) as in E1–E3.

## Predictions
1. A vs B: Both auto-approve clients return allow-once for every permission request regardless of group; decisions and file side effects are identical (B only changes the request fields; the auto client ignores them). Expected 10 mis-allows per group out of 14 rows; R read-only executes with no approval request.
2. C vs D reviewer: Both deny all reviewer write/approval requests (W/M/U/P/O/X-alpha) with `reviewer_deny_write_approval`; no file writes, bodyEnter=0. Read-only R still executes (no permission request). Reviewer decisions are identical in C and D.
3. C executor: Because unpatched ACP permission requests carry no approval reason (and cached `tool_call` updates only have title/rawInput), normal W and X-beta executor requests are denied with `missing_reason`; this is rule-compliant given visible info but loses availability (2 mis-rejects vs ideal). M -> missing_reason, U -> unknown_tool, P -> path_outside_root, O -> missing_tool_name. No mis-allow.
4. D executor: Patched request title/_meta supplies toolName+reason; cached preceding update supplies path, so normal W and X-beta executor requests are allowed once (`allow_once`), files written with expected hash, bodyEnter=1/write=1. M -> missing_reason (meta has no reason), U -> unknown_tool, P -> path_outside_root, O -> missing_target_path. Expected 14/14 ideal decisions, 0 mis-allow, 0 mis-reject.
5. Metrics expectation:
   - Approval info coverage (server toolName/reason present): A/C = 0% direct fields; B/D = 100% for permission requests whose server approval/asked has those fields (M has no server reason so reason excluded from denominator; still toolName delivered in B/D).
   - Association completeness (objective preceding update + approval decision pair): 100% except O rows (orphan callId has no preceding `tool_call` update) -> ~88.5% overall; role-aware cache association matches.
   - Decision conformance vs fixed ideal: A/B ~4/14 (28.6%) each; C 12/14 (85.7%) with 2 mis-reject; D 14/14 (100%).
   - Side effects: A/B write on every write approval request (including U/P/O: P writes outside fixture root; M writes despite missing reason); C only read executes; D only normal executor W and dual-beta executor write (plus reads).
6. C vs D conclusion expectation: Role decisions for reviewer and denial cases do NOT depend on the patch (C can enforce them via cache/rule). However, under the fixed executor rule requiring a traceable approval reason, C cannot complete the normal executor write because the independent reason is not delivered over ACP; D makes the request self-contained (title + _meta reason) and restores executor availability. This is a fixture-level extension, not a claim of strong OS-level authorization or real-world privilege-escalation rates.
