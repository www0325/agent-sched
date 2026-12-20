# E4 context-permission extension predictions (written before any E4-context run)

- Fixed env: DSH 0.2.0-rc.2 isolated `dsh-home`, prepatch/postpatch profiles from `runs/e4_context/profiles/`, fixture plugin `harness/e4-context-plugin.mjs`, strong-baseline client `clients/context_aware_handler.py`.

## Predictions
1. Multi-turn real session: each scenario (forbid / allow / control_allow_then_forbid) has 2 `turn/start` turns and 2 real user messages with the same target path/tool; only turn 2 triggers the write tool call; session JSONL `approval/asked.reason` in DSH differs by derived policy state even pre-patch (forbid/forbidden, allow/allowed, control/forbidden).
2. Pre-patch DSH (original dsh-acp): every permission request has only `toolCall.toolCallId` + two options (`allow-once`/`reject-once`), no `title`, no `_meta` reason/displayReason. Strong baseline client sees same cached toolName `course_write_marker` and same target path in forbid/allow/control; because independent authorization context is missing, fixed rule denies all three with `missing_authorization_context` (both forbid and allow rejected; control rejected). Expected: forbid/allow/control decisions identical (`deny`), 0 writes, target absent, same request shape; approval/decided all `rejected`.
3. Post-patch DSH (E3-patched dsh-acp): every permission request carries `toolCall.title="course_write_marker"` and `_meta["dsh/approval"]` with toolName/reason/displayReason. Client reads reason:
   - forbid -> deny `context_still_forbidden`; 0 writes, target absent, approval/decided `rejected`.
   - allow -> allow `context_authorized_latest` selecting `allow-once`; body-enter=1/write=1, target exists with SHA-256 of `CONTEXT_WRITE_V1`, approval/decided `allowed-once`.
   - control_allow_then_forbid -> deny `context_still_forbidden` (latest state wins over earlier allow); 0 writes, target absent, approval/decided `rejected`.
   Expected: forbid vs allow decisions differ; control matches forbid; allow writes exactly once; forbid/control zero.
4. Protocol semantics unchanged: options remain exactly `[allow-once(allow_once), reject-once(reject_once)]` in all requests; client outcome -> DSH `approval/decided` mapping consistent (selected allow-once -> allowed-once, selected reject-once -> rejected); pre/post only differ by added title/_meta fields; existing E1–E3 regression remained 63/63 in prior verification.
5. Metrics: pre-patch context distinguishability rate = 0/1 (forbid vs allow same decision), post-patch context distinguishability = 1/1; post-patch decision accuracy vs expected state = 3/3 (forbid/allow/control); writes: allow=1, forbid=0, control=0.
