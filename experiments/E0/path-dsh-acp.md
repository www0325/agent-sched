# E0-B：DSH ACP server 原生链路（源码静态核对 + 实跑证据）

> 源码根：`<NODE_HOME>/node_modules/@deepseek-ai/dsh/node_modules/@deepseek-ai/`（0.2.0-rc.2）。
> 状态：**查过（静态源码）** + **实际运行**（E1-E3 最终矩阵与 E0-B 真实模型调用，见第 6 节证据路径）。

## 1. 启动与传输（查过）

- `dsh --profile acp`：
  - `dsh-acp-app/cordis.patch.yml:12-21` 在 base 上插入 `acp-app-startup` 与 `acp`（`@deepseek-ai/dsh-acp`，`inject:[acpAppStartup]`，默认 `provider: deepseek-official, model: deepseek-v4-flash`）；`:23-24` 禁用 `hmr`；`:9-10` 禁用 `session-title-llm`。
  - `dsh-acp-app/lib/index.js:20-25` 定义 `dsh --profile acp` 零参数命令；`:31-38` `apply` 中 `exitOnStdinEnd(ctx, "acp-app.stdin")` 并在命令行解析成功后 `ctx.provide(ACP_APP_STARTUP_SERVICE,{accepted:true})`。
  - 传输：`dsh-acp/lib/index.js:1318-1323` 默认 `ndJsonStream(Writable.toWeb(process.stdout), Readable.toWeb(process.stdin))`，用 `@agentclientprotocol/sdk` 的 `agent({name:"deepseek-harness-acp"})` 注册所有 handler（`:1323`）。
  - `initialize` 返回能力：`dsh-acp/lib/index.js:1141-1166`（`protocolVersion`、`sessionCapabilities:{close,list,resume}`、`promptCapabilities` 图像条件、`authMethods:[]`）。

## 2. RPC 方法表（查过）

| 方法 | 实现位置 | 输入 → 输出/副作用 |
|---|---|---|
| `initialize` | `dsh-acp/lib/index.js:1141-1166` | 无参或 `_params` → `{protocolVersion, agentInfo, agentCapabilities, authMethods}` |
| `session/new` | `:1168-1207` | `{cwd, mcpServers, additionalDirectories?}`（`validateWorkspaceParams` `:1410-1413`）→ `{sessionId, configOptions}`；创建顶层 Agent，失败清理 `record.close` |
| `session/resume` | `:1208-1255` | `{sessionId, cwd, mcpServers}` → `{configOptions}`；检查已活跃/持久化头/`cwd`；`:1216` 拒绝 `origin==="subagent"` 或 `parentSession!==undefined`；不重放旧 update（`dsh-acp/README.md:68`） |
| `session/list` | `:1256-1285` | `{cwd?, cursor?}` → 分页 `{sessions:[{sessionId,cwd}], nextCursor?}`；过滤 subagent/活跃/无 cwd |
| `session/set_config_option` | `:1286-1295` | `{sessionId, configId, value}` → `{configOptions}`（`AcpModelControl.set` `:388-410`） |
| `session/close` | `:1296-1308` | 关闭并 flush（`AcpSession.close` `:948-985`） |
| `session/prompt` | `:1309-1312` → `AcpSession.prompt` `:796-865` | `{sessionId, prompt:[...]}` → `{stopReason}`；一次仅一个在途 prompt（`:798`） |
| `session/cancel` | `:1313-1316` → `AcpSession.cancel` `:868-872` | 取消在途 prompt/自主工作 |
| `session/update`（通知） | 服务端 `notify` `:1094-1101`，事件映射 `:878-909` | 仅发给已连接客户端 |
| `session/request_permission`（服务端请求） | `:1116-1139` | `approval/request` waterfall 监听器；`ownedRecord`/`callId` 检查，`drainUpdates()` 后发请求，等待客户端 `{outcome}` |

## 3. 消息/事件映射（查过）

- 工具调用前 update：`dsh-acp/lib/index.js:592-601`（`tool_call`：`toolCallId: event.data.callId`、`title: event.data.name`、`kind:"other"` 硬编码、`status:"in_progress"`、`rawInput: parseToolArguments(event.data.arguments)`）。
- 工具结果 update：`:608-624`（`tool_call_update`：`toolCallId: message.toolCallId`、`status: message.isError===true ? "failed":"completed"`、`content`）。
- 助手文本/思考：`:562-586`（`assistantUpdates`）、`:880-892`（`assistant/message` → `outputTail` 串行发送）；usage：`:626-635`。
- 会话事件过滤与排序：`:878-909` `onSessionEvent`：`assistant/message`/`tool/call`/`tool/result` 分别排队；`outputTail` 保证顺序；`:940-942` `drainUpdates()` 用于审批前等待之前 update 发出。
- 模型配置：`AcpModelControl` `:316-527`；`configOptions` 由 `llm.listProviders()`/`listModels()` 生成（`:418-513`），模型值编码 `JSON.stringify([provider, model])`（`:525-527`）；prompt 前的选择在 `:826-838` 快照并 pin 整个 turn。
- 会话持久化：`dsh-base/cordis.patch.yml:126-132` 挂载 `@deepseek-ai/dsh-session-persistence-jsonl`，root `dshHomePath('sessions')`；文件布局 `projectDir/sessionDir/generationLogPath` 见 `dsh-session-persistence-jsonl/lib/index.js:902-940`；压缩配置 `JsonlCompressionSchema` `:2297`（默认 zstd，可选 `none`；实验隔离 profile 设为 `none` 以保留明文 JSONL，同时保留真实 persistence 插件）。

## 4. 审批与工具执行前路径（查过）

- 工具管线：`dsh-agent-loop/lib/index.js:506-532` `executeToolCalls` 把 model tool-call 映射为 `{callId, name, arguments, agent, signal}`；`runGroup` `:551-640` 中 `:580` 先 append `tool/call`，`:582` `prepare`，`:586` `dispatch`/完成后 `:570-571` `appendToolResult`；`tool/call` 事件结构 `:681-689`，`tool/result` 结构 `:691-707`。
- `tools/pre-execute` waterfall：`dsh-tools/lib/index.js:3214-3273` `prepareExecution`：
  - `:3224-3225` `ctx.waterfall(carrier, "tools/pre-execute", exec, () => ({kind:"allow"}))`；
  - `:3226-3229` `gate.kind === "ask"` 时调用 `serviceAsk(exec, gate)`；
  - `:3230-3266` 根据 decision 走 `cancel`/deny/allow -> `dispatch`；`:3294-3318` `dispatchToolBody` 才执行工具体（`bodyInvoked=true` 在 `:3309`）。
- `serviceAsk`：`dsh-tools/lib/index.js:3439-3491`：调用 `approval.request({agent: exec.agent, toolName: exec.name, callId: exec.callId, reason: ask.reason, displayReason: ask.displayReason, signal: exec.signal})`（`:3455-3462`）；outcome 映射到 allow/deny 与原因文本 `:3463-3490`（`rejected` -> `the user rejected tool ...`；`cancelled` -> `approval for tool ... was cancelled`；`unavailable` -> no approval channel）。
- ApprovalService：`dsh-user-approval/lib/index.js:128-144` `request(req)`：先检查 open turn（`:130`），追加 `approval/asked {id, toolName, callId?, reason?}`（`:132-137`），等待 `decide`（`:138`），追加 `approval/decided {id, outcome}`（`:139-142`）；`decide` `:172-189`：aborted -> `cancelled`，policy `never` -> `rejected`，否则 `ctx.waterfall(..., "approval/request", req, () => "unavailable")`（无 answerer 时 fail-closed）。
- 沙箱升级审批：`dsh-sandbox/lib/index.js:99-123` `approveEscalation`：仅当 strict wider（`WIDER_MODES` `:30-33`、`ESCALATION_TARGETS` `:42`）时调用 `approval.approver.request({toolName, callId, reason:\`escalate sandbox to ${mode}: ${justification}\`, displayReason:{en,zh}, signal})`（`:105-115`）；`allowed-once` 返回 mode，其他抛错（`:116-121`）。
  - fs 工具接线：`dsh-tool-fs/lib/index.js:1122-1144` `FsSandboxController.resolvePolicy`（`approveEscalation` `:1128-1139`）；`write` 工具 execute `:579-600` 先 `resolvePolicy` 再写入；沙箱拒绝映射 `:1159-1163`。
  - pwsh 工具接线：`dsh-tool-pwsh/lib/index.js:332-347` `approvePwshEscalation`；execute `:611-618` 先审批升级再 resolve/execute；sandbox-policy 模式定义 `dsh-sandbox-policy/lib/index.js:92-152`（resolve `:139-145`）。
- ACP 审批 bridge（**现状，未打补丁**）：`dsh-acp/lib/index.js:1116-1139`：
  - `:1117-1118` `ownedRecord(request.agent)`；非 owned 或 **`request.callId === undefined`** 时 `return next()`（不崩，继续 waterfall）；
  - `:1120` `record.drainUpdates()` 等前序 update 发出；
  - `:1121-1133` 原始 `params` 只有 `{sessionId, toolCall:{toolCallId: callId}, options:[allow-once, reject-once]}`（**没有 title/kind/reason/_meta**）；
  - `:1134` `conn.request(methods.client.session.requestPermission, params)`；
  - `:1135-1138` outcome 映射：`cancelled` -> `"cancelled"`；`optionId === "allow-once"` -> `"allowed-once"`，其余 -> `"rejected"`。
- ACP 类型（查过）：`@agentclientprotocol/sdk@1.4.0` `dist/schema/types.gen.d.ts:108-131` `RequestPermissionRequest {sessionId, toolCall: ToolCallUpdate, options, _meta?}`；`:140-196` `ToolCallUpdate {toolCallId, kind?, status?, title?, name?(UNSTABLE), content?, locations?, rawInput?, rawOutput?, _meta?}`；`:604-637` `PermissionOption {optionId,name,kind}` / `PermissionOptionKind = "allow_once"|"allow_always"|"reject_once"|"reject_always"`。因此补丁只使用标准 `title` 与 `_meta`，不触碰 UNSTABLE `name`。

## 5. 审批相关事件/字段原始结构（查过 + 实跑）

- `approval/asked`：`{id, toolName, callId?, reason?}`（`dsh-user-approval/lib/types/types.d.ts` 中 `SessionEventMap`；实跑证据 `runs/final/prepatch/E1_allow/session.jsonl`）。
- `approval/decided`：`{id, outcome}`，`outcome ∈ {allowed-once, rejected, cancelled, unavailable}`（同上；实跑 `runs/final/*/session.jsonl`）。
- ACP 原始 `session/request_permission`：`runs/final/prepatch/E1_allow/acp-trace.jsonl`（工具：`tool_call` update 先带 `title=course_write_marker` + `rawInput`，随后 permission 只有 `toolCallId`+options）。

## 6. 实跑证据（实际运行，非推测）

- 固定模型 + 真实 dsh-acp/工具/审批/JSONL：`runs/final/prepatch/` 与 `runs/final/postpatch/`（含 S0/E1/E2/E2_cancel/S2/E2c/E2b + CX_normal/CX_no_callid/CX_dual）；入口 `sessions` 与 `approval/asked`/`approval/decided`/`tool/result` 已摘录进各 run 的 `summary.json`、`collected.json`、`session.jsonl`、`acp-trace.jsonl`。
- 真实模型 + 默认 `acp` profile（隔离 home）：方向 A `E0-B/direction-a/{summary.json,acp-trace.jsonl,session.jsonl}`（`session/resume` 续聊 `E0-B/direction-a-resume/`）；调度层 agent-cast 真实模型 `E0-B/direction-a-dispatcher/`；方向 B `E0-B/direction-b/run/`（skill 工具加载 `e0b-cast` → pwsh 首次被沙箱拒绝 → 第二次带 `sandbox_permissions:"danger-full-access"` 触发审批 `allow-once` → `cast.py` -> OpenCode 返回 `E0B_AGENT_OK` → DSH 最终回复）。
- 详细版本与环境：`env/versions.md`；`E0-B/session-map.json`。
