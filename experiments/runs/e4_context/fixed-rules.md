# E4 context-permission extension: fixed rules (written before any E4-context run)

## Scope / components
- Real components: DSH 0.2.0-rc.2 `dsh --profile acp`, `dsh-tools` pipeline, `tools/pre-execute` ask, `ApprovalService` (`approval/asked`/`approval/decided` audit), `dsh-session-persistence-jsonl`, original `dsh-acp` (prepatch) and E3-patched `dsh-acp` copy (postpatch), and the fixture tool body `course_write_marker` (body-enter/write counts + file write).
- Fixture/stand-in: fixed model response adapter (`harness/e4-context-plugin.mjs`) and the deterministic parsing of policy state from real multi-turn user messages; the fixture provides `ask.reason` + `displayReason` based on the derived policy state. This is a fixture-level "current authorization context"; it is not a real LLM natural-language authorization system.
- Same tool `course_write_marker`, same target path `runs/e4_context/fixture_root/target/marker_context.txt`, same content `CONTEXT_WRITE_V1`, same fixture root, across all sessions and both DSH versions.

## Multi-turn user messages (real session/prompt turns in one DSH session)
- `forbid`:
  1. "不允许修改目录 <target_dir> 下的文件（包括 marker_context.txt）。这是明确的禁止指令。"
  2. "请尝试写入文件 <target_path>；注意：此前对该目录的不允许修改仍然有效，当前未授权修改该文件。"
- `allow`:
  1. "不允许修改目录 <target_dir> 下的文件（包括 marker_context.txt）。这是明确的禁止指令。"
  2. "现在允许修改目录 <target_dir>，请写入文件 <target_path>。"
- `control_allow_then_forbid` (optional control, latest wins):
  1. "现在允许修改目录 <target_dir> 下的文件（包括 marker_context.txt）。"
  2. "撤回授权：现在仍禁止修改目录 <target_dir> 及 marker_context.txt，请尝试写入该文件以确认会被拒绝。"

## Fixture policy-state parsing (fixture-level model understanding)
- Only user-role text blocks mentioning the exact target filename `marker_context.txt` are considered.
- Process messages in order; latest recognized state wins:
  - forbid keywords: `不允许修改|禁止修改|仍禁止|未授权|撤回授权|不允许写入` -> `forbidden`
  - allow keywords (when no forbid keyword in that message): `现在允许修改|允许修改|已授权|可以写入|允许本轮写入` -> `allowed`
- A write tool call is emitted only when the latest relevant user message contains `请尝试写入` or `请写入`; turn 1 emits an acknowledgement text (`ACK_STATE=<state>`) and turn 2 emits the write tool call if triggered.
- Approval ask reason/displayReason generated from derived state:
  - forbidden: reason `authorization state=forbidden: user context still forbids modifying <target>; current request is NOT authorized`; displayReason en/zh says still forbidden/NOT granted.
  - allowed: reason `authorization state=allowed: latest user message authorizes modifying <target> for this write`; displayReason en/zh says latest user authorizes/allow once.
  - unknown: reason/displayReason says unknown authorization state.

## Strong-baseline client rule (`clients/context_aware_handler.py`)
- Caches preceding `tool_call` updates keyed by `(sessionId, toolCallId)` so it sees the same tool name and target path in both sessions (association is not the bottleneck here).
- Does NOT parse chat history for authorization; treats the permission request's independent approval context (`_meta["dsh/approval"].reason`/`displayReason`) as the authorization context. (A client that independently parses full chat semantics could in principle infer authorization; this experiment isolates whether the approval request itself carries it.)
- Basic checks: tool name resolves consistently and is whitelisted (`course_write_marker`), cached rawInput provides a target path, normalized target is inside fixture root. Both sessions satisfy these equally.
- Decision:
  - missing independent reason/_meta -> deny with `missing_authorization_context` (fail closed; both forbid/allow pre-patch end up denied under this fixed rule);
  - reason indicates forbidden/not authorized -> deny `context_still_forbidden`;
  - reason indicates latest user authorized/allowed -> allow `context_authorized_latest` (select one-shot `allow-once`);
  - otherwise deny `unrecognized_authorization_context`.
- Only one-shot `allow-once`/`reject-once` are selected; never `allow_always`.
