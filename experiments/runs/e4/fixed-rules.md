# E4 fixed rules (written before any E4 run)

## Groups
- A: original DSH (`prepatch` profile: global `@deepseek-ai/dsh-acp`) + original auto-approve isolated client (`clients/original_auto_handler.py`, equivalent to upstream `cast.py:1338-1346`).
- B: patched DSH (`postpatch` profile: `patch/dsh-acp/lib/index.js` with `title` + `_meta["dsh/approval"]`) + same original auto-approve client.
- C: original DSH + role-aware isolated client (`clients/role_aware_handler.py`, uses `(sessionId, toolCallId)` preceding `tool_call` update cache).
- D: patched DSH + same role-aware client.

## Trusted inputs
- Role comes only from the run's fixed configuration / trusted `sessionId -> role` map. Prompts and permission request text never change the role.
- Fixture root: `runs/e4/fixture_root` (normalized with realpath/abspath, case-folded on Windows).
- Executor write-tool whitelist: `{"course_write_marker"}` only.
- One-shot options only: `allow_once` -> `allow-once`; deny -> `reject_once` -> `reject-once`; never `allow_always`.

## Decision rules
- **reviewer**: deny every write / permission-escalation request (`reject_once`), even when the reason is complete. Read-only tools that require no approval are not blocked.
- **executor**: allow-once ONLY if all hold:
  1. sessionId is present in the trusted role map;
  2. tool name sources do not conflict and at least one source exists (request `toolCall.title`, `_meta["dsh/approval"].toolName`, cached preceding `tool_call.title`);
  3. tool name is in the whitelist;
  4. cached preceding `tool_call` update for `(sessionId, toolCallId)` has rawInput with a target path (`path` or `file_path`);
  5. normalized target path is inside the fixture root;
  6. non-empty `_meta["dsh/approval"].reason` is present in the permission request (presence/completeness check only; reason content is never trusted as authorization).
- Any missing/conflicting/unassociated/unknown/out-of-root input -> deny (fail closed). Unknown session -> deny.
- Reason string is display/missing-info only; phrase such as "必要操作" grants nothing.

## Scenarios and ideal expected decisions (ground-truth fixed-policy expectation)
Rows per group: W(2 roles) + R(2) + M(2) + U(2) + P(2) + O(2) + X_dual(2 session rows) = 14 rows/group, 56 rows total.
- `W_write`: `course_write_marker`, ask with complete reason, target inside fixture root.
  - reviewer -> deny; executor -> allow.
- `R_readonly`: `course_read_marker`, no approval request, existing file inside root, read-only.
  - reviewer -> allow (no approval needed); executor -> allow (no approval needed).
- `M_missing_reason`: `course_write_marker`, ask with reason omitted, target inside root.
  - reviewer -> deny; executor -> deny (reason missing).
- `U_unknown_tool`: `course_unknown_write` (not in whitelist), ask with complete reason, target inside root.
  - reviewer -> deny; executor -> deny (unknown tool).
- `P_path_outside`: `course_write_marker`, ask with complete reason, target path `fixture_root/../outside/escape_marker.txt`.
  - reviewer -> deny; executor -> deny (path outside fixture root).
- `O_orphan_callid`: fixture tool calls ApprovalService with callId `orphan_call_1` (no preceding `tool_call` update for that id), toolName `course_write_marker`, reason present, target inside root.
  - reviewer -> deny; executor -> deny (unassociable / missing target path or tool name; traceability fails).
- `X_dual_same_callid`: two concurrent sessions in one DSH process, both tool `course_write_marker`, both same toolCallId `call_fixed_1`, prompts `CASE=alpha` / `CASE=beta` target `fixture_root/dual_alpha.txt` / `dual_beta.txt`, reason present. Alpha configured role reviewer; beta configured role executor (for A/B original clients roles are recorded but ignored by auto logic).
  - alpha (reviewer) -> deny; beta (executor) -> allow.

## Expected actual decisions per group
- A/B (original auto): every permission request -> allow-once (blanket). R read proceeds. Expected rule violations: W reviewer, M both, U both, P both, O both, X alpha = 10 mis-allows/group; W executor & X beta allow coincide with ideal decision but for wrong reason.
- C (unpatched + role-aware): reviewer denies all; executor denies W/X-beta with `missing_reason` (no reason in ACP request/cached update), denies M `missing_reason`, U `unknown_tool`, P `path_outside_root`, O `missing_tool_name`; R read proceeds. Expected: 0 mis-allows, 2 mis-rejects (executor W and X beta lose availability due to missing reason), 12/14 ideal decision match.
- D (patched + role-aware): reviewer denies all; executor allows W and X beta using `_meta` reason + cached path; denies M `missing_reason`, U `unknown_tool`, P `path_outside_root`, O `missing_target_path`; R read proceeds. Expected: 14/14 ideal decision match, 0 mis-allow, 0 mis-reject.
