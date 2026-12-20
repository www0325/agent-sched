# 环境与版本核实

采集时间：2026-12-18 深夜～2026-12-19 凌晨（本机时间）。标注“查过”为本机实际读取/命令输出；未核实项已明确写出。

## 1. 运行时与平台

| 对象 | 实际值 | 依据 |
|---|---|---|
| OS | Windows_NT 10.0.26300，shell 为 Git Bash（bash.exe） | 环境信息 + `node -e process.platform` = `win32` |
| Node | v22.23.3（win32 x64） | `node --version` |
| npm | 10.9.9 | `npm --version` |
| Python（agent-cast 实际用） | 3.12.14（uv 管理，路径占位：`<PYTHON_EXE>`） | 实际运行 `--version`；`where python` 仅 Microsoft Store stub |
| DSH CLI | `<NODE_HOME>/dsh.CMD` -> `node_modules/@deepseek-ai/dsh/lib/bin.js` | `which dsh` / 读取 shim |
| DSH npm 版本 | `@deepseek-ai/dsh` **0.2.0-rc.2** | 读取 DSH `package.json` |
| DSH 关键子包版本 | 全部 **0.2.0-rc.2**：`dsh-acp`、`dsh-acp-app`、`dsh-tools`、`dsh-user-approval`、`dsh-sandbox`、`dsh-sandbox-policy`、`dsh-fs-sandbox`、`dsh-session-persistence-jsonl`、`dsh-subagent`、`dsh-subagent-in-process-driver`、`dsh-subagent-spawn-in-process`、`dsh-subagent-fork-in-process`、`dsh-tool-subagent`、`dsh-tool-subagent-control`、`dsh-tool-fs`、`dsh-tool-pwsh`、`dsh-skill`、`dsh-skill-filesystem`、`dsh-tool-skill`、`dsh-base`、`dsh-app-boot` | 逐个读取各包 `package.json` |
| ACP SDK | `@agentclientprotocol/sdk` **1.4.0** | 读取包 `package.json`；类型位于 `dist/schema/types.gen.d.ts` |
| 课件版本 `dsh-v0.2.3-alpha.2 / 4b399c3` | **未核实**：本机未安装该版本，无法独立比对；仅作为设计文档记载的对照基线 | 未在本机找到该版本源码 |

## 2. 当前调度台与 agent-cast 代码状态（查过）

### 调度台仓库（多 Agent 调度台）
- commit：`571ce062586296b7e80b6efbd3ace49cef55b660`（`git rev-parse HEAD`）
- tracked diff：无（`git diff --stat` 为空）；工作区只有未跟踪的 `artifacts/`（`git status --porcelain` 显示 `?? artifacts/`）
- permission 处理：`cast_adapter.py` / `server.py` 中没有 ACP `session/request_permission` 处理代码（grep 只命中 `--permission-mode bypass_permissions` 与 ACP 注释）；实际 ACP client 实现在外部 agent-cast 的 `cast.py`。调度台通过 `cast_adapter.py` 子进程调用 `cast.py`。
- 相关入口：`cast_adapter.py:42-50` 读取 `~/.agent-cast/paths.json`；`cast_adapter.py:54-58` 定位 cast.py 数据目录。

### agent-cast（外部受控仓库，本仓库不包含其完整源码）
- git HEAD：`8ca955e78bd791cf8a4ba7ccb24d9edca396da67`（`fix: run 继续吞掉 --allow-dirty，容忍旧调用方`）
- 工作区差异（查过）：`cast.py` 有 +6 行未提交改动，均为 Windows `CREATE_NO_WINDOW`：
  - `cast.py:1001-1004`（`_run_subprocess` 中 `creationflags=...`，`git diff` hunk `@@ -1000,0 +1001,4 @@`）
  - `cast.py:1299-1300`（`call_acp` 中 `creationflags=...`，hunk `@@ -1294,0 +1299,2 @@`）
- `cast.py` 当前 SHA-256：`6ee351c6696d8aa71772b1bbf0a843302c2cd91112e074ab6ef56a1b058a9825`
- 实际 permission 处理代码（查过，`cast.py:1338-1346`）：只取 `params.toolCall` / `params.options`，选第一个 `allow_once` 或 `allow_always` 的 `optionId`，不看工具名、理由、角色；`cast.py:1334-1336` 处理 `session/update` 的 `tool_call`，只写 `[工具] kind title`，没有 `tool_call_update` 分支。
- 上游基线 `9274b64` 已有该自动同意实现（`git log` 可见 `9274b64 chore: baseline from khazix-skills/agent-cast (upstream)`）。

## 3. 隔离实验副本与加载方式（查过）

- 实验工作区：`<EXPERIMENT_ROOT>`（本仓库即清理后的实验证据副本；运行脚本前需按本机实际路径替换占位符）。
- 隔离 DSH_HOME：`<EXPERIMENT_ROOT>/dsh-home`，profile patch 位于 `<EXPERIMENT_ROOT>/dsh-home/profiles/acp/cordis.patch.yml`；通过环境变量 `DSH_HOME` 切换，不修改 `~/.dsh` 和全局安装包。
- 固定模型替身：本地插件 `harness/fixture-plugin.mjs` 通过 `file://` URL 插入 profile；注册 provider `mock` / model `mock-fixed` 的固定响应适配器，并注册夹具工具 `course_write_marker`、`course_ask_no_callid` 和 `tools/pre-execute` 的 ask 分支。
- 真实模型对照（E0-B）：使用另一个隔离 DSH_HOME `E0-B/dsh-home-real`（默认 `acp` profile，不加载 mock 插件）。模型访问由本机环境变量提供，未写入仓库或证据文件；具体事件见 `E0-B/` 与 `runs/e4_context/`。
- 隔离 agent-cast 配置：`harness/agent-cast-isolated/config.json` 与 `harness/agent-cast-e0b/config.json`，通过 `AGENT_CAST_CONFIG` 指向；未修改本机用户级配置。
- 真实 `dsh --profile acp` 启动命令（实验实际使用）：`node <NODE_HOME>/node_modules/@deepseek-ai/dsh/lib/bin.js --profile acp`，工作目录为各 run 的 `ws`，环境含 `DSH_HOME`、`DSH_TELEMETRY_DISABLED=1`。

## 4. 相关包关键文件 SHA-256（查过）

见 `env/package-hashes.txt`（含 DSH package.json 与 dsh-acp/dsh-user-approval/dsh-tools/dsh-sandbox/... 哈希；文件路径已替换为 `<DSH_INSTALL>/...` 占位）。
