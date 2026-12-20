# E0 子 Agent 运行级验证（固定模型夹具 + 真实 DSH 组件）

- 执行时间：2026-12-19 凌晨（本机）
- 环境：DSH `@deepseek-ai/dsh` **0.2.0-rc.2**，隔离 `DSH_HOME`，profile 使用 `runs/e0_subagent/profiles/prepatch-e0sub.patch.yml`（原版 `dsh-acp` + `mock` 固定模型 provider + E0 专用夹具插件 `harness/e0-subagent-plugin.mjs`；compression none）。
- 验证层级：**模型侧替身 + 真实 DSH 组件**：真实 `dsh --profile acp`、真实 `subagent`/`subagent_fork` 工具、真实 spawn/fork in-process provider 与 child-agent 驱动、真实 `dsh-tools` 管线、真实 `ApprovalService`、真实 JSONL session 持久化。**没有使用真实模型**；不是真实多 Agent 编排实验。
- 脚本：`harness/run_e0_subagent.py`、`harness/e0-subagent-plugin.mjs`；原始证据：`runs/e0_subagent/{basic,child_write,fork}/`（`summary.json`、`acp-trace.jsonl`、`session_parent.jsonl`、`child_sessions/<child-id>.jsonl`、`plugin-trace/fixture-events.jsonl`、`dsh-stderr.log`）。

## 场景与实跑结果

### 1. 基本 spawn（前台）

- 父 prompt：`E0_SUBAGENT_PARENT_BASIC`；固定模型父请求发出工具调用 `subagent(description="e0 basic child", prompt="E0_CHILD_BASIC", run_in_background=false)`。
- 真实结果：父 session 工具结果 `isError=false`，文本 `CHILD_FINAL_OK`；父最后 assistant 文本 `PARENT_BASIC_DONE`；`prompt_response.stopReason=end_turn`。
- 子 session 文件头：`id=ed840b09-4ff2-472d-b301-6ad44106cbee`、`parentSession=<父 session>`、`origin="subagent"`、`delegationDepth=1`、`isSeeded=false`。
- ACP 可见性：父 session `session/close` 后调用 `session/list`，仅返回父 session；对子 session id 调用 `session/resume` 返回 JSON-RPC `-32602 Invalid params: session is not resumable: ed840b09-...`。
- ACP 更新流：只有父 session 的 `tool_call(subagent)` / `tool_call_update` / `agent_message_chunk`，无子会话事件转发。

### 2. 子会话写工具审批被钉成 `never`

- 父 prompt：`E0_SUBAGENT_PARENT_WRITE`；父调用 `subagent(prompt="E0_CHILD_WRITE", run_in_background=false)`；子固定模型调用夹具写工具 `course_write_marker(path=".../child_marker.txt", content="CHILD_SHOULD_NOT_WRITE")`，其 `tools/pre-execute` 返回真实 `kind:"ask"` 且带 reason。
- 子 session 事件（`runs/e0_subagent/child_write/child_sessions/eb84e326-15be-4172-abe0-1fbeba1ea004.jsonl`）：
  - `approval/policy {"policy":"never","source":"delegation"}`；
  - `tool/call course_write_marker` -> `approval/asked {toolName:"course_write_marker", callId:"call_child_1", reason:"e0 subagent child approval fixture reason"}` -> `approval/decided {outcome:"rejected"}`；
  - `tool/result isError=true`: `Error: the user rejected tool "course_write_marker"`；
  - 子最后 assistant 文本 `CHILD_WRITE_DONE`；父工具结果文本 `CHILD_WRITE_DONE`；父最后 `PARENT_WRITE_DONE`。
- 副作用：夹具插件事件无 `body-enter`/`write`（工具入口未进入）；目标文件 `child_marker.txt` 不存在（`target_exists=false`, `target_sha256=null`）。
- ACP 审批通道：`permission_request_count=0`（`never` 策略下 `ApprovalService.decide` 直接 `rejected`，不进入 `approval/request` waterfall，因此不向 ACP 客户端发 `session/request_permission`）；ACP 更新流只有父 `subagent` 工具调用，无子 `course_write_marker` 工具调用。
- 与静态源码对应：`dsh-subagent/lib/index.js:535-542`（固定 `approvalPolicy:"never"`）、`:552-562`（写 `approval/policy source:"delegation"`）、`dsh-user-approval/lib/index.js:172-175`（`never` 下直接 `rejected`）。

### 3. fork 基本路径

- 父 prompt：`E0_SUBAGENT_PARENT_FORK`；父调用 `subagent_fork(description="e0 fork child", prompt="E0_CHILD_FORK")`；子返回 `CHILD_FORK_FINAL`；父工具结果 `CHILD_FORK_FINAL`，父最后 `PARENT_FORK_DONE`。
- 子 session header：`origin="subagent"`、`parentSession=<父 session>`、`delegationDepth=1`、`isSeeded=false`（说明：fork 只继承已完成轮前缀；父 session 在同一 turn 内尚未 `turn/end`，没有已完成轮可 seed，因此本轮按源码 `dsh-subagent-fork-in-process/lib/index.js:23-28,48-50` 退化为空 seed，不是失败）。
- 同样验证：`session/list` 不含子 session；`session/resume` 子 session 返回 `-32602 session is not resumable`。

## 结论与限制

- 实跑证实 E0 静态链路的关键断言：spawn/fork 子 Agent 为独立子 session（`origin:"subagent"`、`parentSession`、`delegationDepth:1`），结果经父工具结果回传；子 Agent 审批策略为 `never` 且 ask 直接 `rejected`、不产生 ACP permission 请求、不执行工具体；子 session 在 ACP `session/list` 不可见、`session/resume` 被拒绝、子 session 事件不转发。
- 局限：模型为固定响应替身；未运行真实模型下的子 Agent 任务；fork 未覆盖「已有已完成轮 -> seed 非空」场景；只做了单层子 Agent（未测递归深度上限与 continuable 后台模式）。
