# E0-A：DSH 内部子 Agent 原生链路（源码静态核对）

> **交付整理补注（2026-12-19）**：运行级验证已补充完成，见同目录 `subagent-runtime.md` 与 `runs/e0_subagent/`；本文件正文保留原静态源码核对内容。

> 源码根：`<NODE_HOME>/node_modules/@deepseek-ai/dsh/node_modules/@deepseek-ai/`（版本均为 0.2.0-rc.2）。
> 状态：**查过（静态源码读取）**；本轮未实跑子 Agent 会话，运行证据在 E0-B/E1-E3 中不涉及子 Agent。

## 1. 工具与入口（查过）

| 节点 | 符号/文件:行号 | 说明 |
|---|---|---|
| `subagent` 工具（spawn） | `dsh-tool-subagent/lib/index.js:398-490`（定义），`:490-561`（execute）；中文描述见 `:350-352` | `ctx.subagents.start()` / `startContinuable()`；model 可传 `run_in_background` |
| `subagent_fork` 工具（fork） | `dsh-base/cordis.patch.yml:383-388` | provider `fork`，`backgroundMode: one-shot`；工具名 `subagent_fork` |
| 工具行挂载 | `dsh-base/cordis.patch.yml:370-375`（spawn，`backgroundMode: continuable`）、`:383-388`（fork） | 默认 base 同时挂两个 in-process provider（`:352-360`） |
| `send_message` | `dsh-tool-subagent-control/lib/index.js:22-59` | 控制 continuable 子 Agent 后续消息 |
| `interrupt_agent` | `dsh-tool-subagent-control/lib/index.js:61-100` | 请求子 Agent 停止当前工作 |
| `list_agents` | `dsh-tool-subagent-control/lib/types/list-agents.js:45-131` | 父会话视角列出子 Agent（`dsh-tool-subagent-control/package.json:21-23` 导出入口） |

## 2. 创建 / 派发（查过）

1. `subagent` 工具 execute：`dsh-tool-subagent/lib/index.js:490-520` 构造 `request{label,prompt,parent,...}`；
   - 前台：`:557-560` 调用 `runtimeCtx.subagents.start(config.provider, request)` 并 `settleForegroundRun(...)`；
   - `continuable` 后台：`:521-533` 调用 `startContinuable`，返回 `subagentId`；
   - 普通后台：`:534-555` 用 `ctx.jobs.start` 包装 `subagents.start`。
2. `SubagentService.start` 入口：`dsh-subagent/lib/index.js:3115`（`async start(name, request)`）；`startContinuable`：`:1671`；`sendMessage`：`:1762`；`interrupt`：`:1853-1854` / `:2929-2930`；provider 注册：`:3076-3086`。
3. spawn provider：`dsh-subagent-spawn-in-process/lib/index.js:21-43`（`start()` -> `startInProcessRun(request,{})`，`:34-36`；`prepareContinuable` `:37-39`；`ctx.subagents.registerProvider` `:41-43`）。
4. fork provider：`dsh-subagent-fork-in-process/lib/index.js:23-28` 取父 session 最后一个 `turn/end` 之前的完成轮前缀作为 seed；`:48-54` `startInProcessRun(request,{seed})` / `prepareContinuable`。
5. 子 Agent 组合与发布：`dsh-subagent-in-process-driver/lib/index.js:161-190`
   - `:162` 检查 maxDepth；`:165` `resolveChildDepth`；`:169` `captureDelegatedPolicyOverrides(parent)`；
   - `:171-179` `setup`：`appendDelegatedPolicyOverrides`、`applyChildComposition`、可选结构化输出、descriptor；
   - `:180-189` `parent.ctx.agents.create({sessionId: childId, parentAgent: parent, meta: childSessionMeta(...), seed?, agentOptions: resolveChildAgentOptions(...), setup})`；
   - `childSessionMeta`：`dsh-subagent/lib/index.js:470-480` 写入 `parentSession`、`origin: "subagent"`、`delegationDepth`、`cwd`、`agentPreset`。

## 3. 子会话、工具调用、结果回传与结束（查过）

- 子 Agent 是一个独立 Agent/Session：`dsh-subagent-in-process-driver/lib/index.js:195-229` `drivePublishedRun`
  - `:207-209` 向子 Agent 投递 `createUserMessage({content: prompt, source:{kind:"user"}})`（`child.followup`）；
  - `:211` 等待 `child.whenIdle()`；
  - `:213` `readResult(child, boundary, cancelled, structured)`；`:231-252` 从 activation boundary 之后的子 session 事件读取 `foldConsumedWork(...).end` 与 `finalAssistantOutput(own)`，返回 `{output, stopReason}`（结构化输出时含 `structured`）。
- 子 Agent 的工具注册/审批：子 ctx 通过 `applyChildComposition` 继承父 preset（`dsh-subagent/lib/index.js:510-523`），工具调用仍走同一 `dsh-tools` 管线（见 E0-B/ACP 文档第 4 节）；子 Agent 的 session 事件独立落盘（`dsh-session-persistence-jsonl` 以 session id 分目录）。
- 前台结果回传：`dsh-tool-subagent/lib/index.js:314-331` `settleForegroundRun` 等待 `run.result`，成功返回 `{kind:"foreground", runId, output}`，`run.dispose()` 释放；工具结果随后由 `dsh-agent-loop/lib/index.js:570-575, 691-707` 的 `appendToolResult` 写成父 session 的 `tool/result`，模型在下一 step 可见。
- 后台/持续运行：`tool-subagent/lib/index.js:521-555` 返回 `subagentId`/`jobId`；`dsh-subagent/lib/index.js:1671`（continuable 生命周期）和 `:1762`（`sendMessage`）；ACL 授权检查如 `:954-961`（`authorizeLineage`）、`:1039-1047`（根祖先回溯）。
- 本轮实验中真实 `dsh-acp` 的 `session/close` 也会 `drainContinuableDescendants`：`dsh-acp/lib/index.js:962-968`。

## 4. 审批策略（查过）

- **子 Agent 审批策略被钉成 `never`**：
  - `dsh-subagent/lib/index.js:535-542` `captureDelegatedPolicyOverrides(parent)`：
    `approvalPolicy: parent.ctx.get("approval") === void 0 ? void 0 : "never"`（`:540`）；注释 `:525-531` 明确 “pinned to `'never'` regardless of the parent's own policy”。
  - `dsh-subagent/lib/index.js:552-562` `appendDelegatedPolicyOverrides(childSession, ...)` 把 `{policy:"never", source:"delegation"}` 追加到子 session 的 `approval/policy` 事件（`:557-560`）。
  - `dsh-subagent-in-process-driver/lib/index.js:169, 172` 在子创建窗口内调用上述两步；`dsh-subagent/lib/index.js:1068-1072`（continuable 路径）同样调用。
  - `dsh-user-approval/lib/index.js:152-154` `effectivePolicy(session)` 取会话最后一个 `approval/policy`；`:172-175` `decide` 中 `if (this.effectivePolicy(session) === "never") return "rejected"`（即 `never` 下 ask 在到达 answerer 前直接 `rejected`）。
  - 模型侧提示：`dsh-subagent/lib/index.js:487` `SUBAGENT_DELEGATION_CONTEXT`（"operations that require approval are rejected automatically"），`:510-516` `applyChildComposition` 通过 `systemPrompt.context({name:"subagent:delegation"})` 注册。
- 父会话自己的 `approval` 策略在 `dsh-base/cordis.patch.yml:245-248`（默认 `ask`，`danger-full-access` 时为 `never`）；子 Agent 不继承 `ask`，而是被覆盖为 `never`。
- 沙箱模式可继承父会话显式覆盖（`dsh-subagent/lib/index.js:536-540`：`permissionPreset`/`sandboxMode`），但审批策略始终钉 `never`。

## 5. ACP 可见性 / 可 resume 性（查过）

| 维度 | 代码位置 | 行为 |
|---|---|---|
| 顶层事件转发过滤 | `dsh-acp/lib/index.js:1103-1106`（`ctx.on("session/event", ...)` 只对 `sessions.get(session.header.id)` 且 `record?.ownsSession(session)===true` 转发） | 子会话不在此 map/owns 中，事件不转发给 ACP 客户端 |
| `owns` / `ownsSession` | `dsh-acp/lib/index.js:737-747` | 仅精确等于顶层 `this.agent` / `this.agent.session` |
| `session/list` 过滤 | `dsh-acp/lib/index.js:1266-1274`（`:1267` 排除 `header.origin==="subagent"` 或 `header.parentSession!==undefined`） | 子 Agent 不列出 |
| `session/resume` 拒绝 | `dsh-acp/lib/index.js:1215-1217`（`:1216` `persisted.origin === "subagent" || persisted.parentSession !== void 0` -> `invalidParams("session is not resumable")`） | 子 Agent 不可经 ACP resume |
| 子会话审批 | 见第 4 节（`never` -> `rejected`，不向 ACP 请求） | ACP 视角无逐次审批通道 |
| agent-team 是否在默认 acp profile | `dsh-app-boot/lib/index.js:552-557`（`OPTIONAL_BUNDLES` 含 `@deepseek-ai/dsh-experimental-agent-team-profile`，默认 acp 未启用）；`dsh-acp-app/cordis.patch.yml:12-21` 仅插入 `dsh-acp-app` 与 `dsh-acp` | 默认 `dsh --profile acp` 没有 agent-team 编排 |

## 6. 子 Agent 与 ACP 的差别（静态结论）

| 维度 | 内部子 Agent | ACP 外部会话 |
|---|---|---|
| 边界 | 同一 DSH 进程、`agents.create` 子 Agent，独立 session，`origin:"subagent"` | 独立 ACP 会话，顶层 session |
| ACP 可见性 | 不可见（事件过滤、list 过滤） | 可见（顶层 owned session） |
| 可 resume | 不能经 `session/resume`（`dsh-acp:1216`）；continuable 路径由 DSH 内部续跑 | 可 resume（`dsh-acp:1208-1255`，不重放旧 update，见 `dsh-acp/README.md:68`） |
| 审批策略 | 钉 `never`（ask 直接 rejected） | 默认 `ask`；`approval/request` 经 ACP `session/request_permission` 交给客户端（`dsh-acp:1116-1139`） |
| 结果回传 | 子 Agent final assistant output 作为工具结果回父 session | `session/prompt` 返回 stopReason + `session/update` 通知 |

> 上述均为静态源码核对；E0-B 真实运行只涉及顶层 ACP 会话，未触发子 Agent。
