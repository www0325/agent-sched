# 多 Agent 调度台经 ACP 调用 DSH 时的审批信息缺口与最小补丁

> 来源：本仓库基于 DeepSeek Harness（https://github.com/deepseek-ai/deepseek-harness）的 ACP/审批机制研究，多 Agent 调度参考 agent-cast（https://github.com/KKKKhazix/khazix-skills/tree/main/agent-cast）。

《大语言模型与应用实践》L6 P178–194 期末报告与实验证据仓库。

## 摘要

多 Agent 调度台经 Agent Client Protocol（ACP）调用 DeepSeek Harness（DSH）时，受权限门控的工具调用会触发 session/request_permission。之所以在 DSH 上开发多 Agent 调度台，是因为本机多种 Agent 与 Harness 的调用方式、上下文和会话彼此分散，多角色任务又需要不同模型、不同权限和可共享或独立的上下文；DSH 开源、生态丰富且具备插件装配与 ACP 能力，适合作为统一调度的后端。但接入后发现，原版 dsh-acp 发出的权限请求只包含 toolCall.toolCallId 与 allow-once、reject-once 两个选项，未携带工具名、审批理由和当前授权状态，外部客户端难以据此做出可解释的审批决定。

本文在隔离环境中核对 DSH 原生子 Agent 与 ACP 两条调用链路，使用固定响应模型替身驱动真实 dsh --profile acp、工具管线、ApprovalService、沙箱与 JSONL 持久化，完成正常允许、拒绝/取消、前序缓存对照、审批上下文变化场景与角色消融等实验，并完成双向接入测试，同时静态对读 Pi、OpenClaw、DSH 静态快照与 Claude Code 官方文档。实验将信息缺口定位到 dsh-acp 的审批请求映射。补丁前自包含断言失败，补丁后通过；允许、拒绝、取消三种路径的选项、结果映射、执行计数和目标文件哈希保持一致，最终核对全部通过。同一工具与路径、仅当前授权状态不同的三会话对照显示，补丁前禁止与允许会话因缺少独立理由均被拒绝；补丁后禁止会话被拒、先禁后允会话允许一次并写入文件、先允后禁会话按最新禁止状态拒绝。角色消融则表明，只补字段不会改变自动同意客户端的策略。结果表明，将已有的工具名与审批理由、展示理由写入协议允许的位置，可以在不改变原有审批语义的前提下让审批上下文自包含，但客户端角色策略仍需另行实现。

关键词：DeepSeek Harness；Agent Client Protocol；多 Agent 调度；工具权限审批；访问控制

## 目录结构

```text
.
├── README.md              # 本文件：论文摘要、目录结构、环境与复现入口
├── report.pdf             # 最终报告（PDF 共 11 页，含封面 1 页；5 张图、4 张表；无个人身份信息）
├── manifest.json          # 版本、环境、实验范围、关键结果与文件索引
├── SOURCES.md             # 上游项目与第三方材料来源
├── NOTICE.md              # 第三方来源、版本/commit、许可证状态与未分发快照说明
├── LICENSE                # 本仓库原创代码/报告/文档的 MIT 许可证
├── .gitignore             # 忽略原始压缩会话、缓存、临时文件与本地密钥文件
├── SHA256SUMS             # 本仓库文件完整性清单（不含自身）
├── figures/               # 报告配图 fig1–fig5（PNG，部分含 SVG/MMD 源及说明；图3已按 report.pdf 内嵌图同步）
├── fixtures/              # 固定模型/审批夹具插件（与 experiments/harness 对应副本）
├── patch/                 # dsh-acp 最小补丁 diff、原版/补丁副本与类型定义（含 DSH LICENSE）
├── tests/                 # 断言与验证脚本副本（适配仓库根路径）
└── experiments/           # 实验专属证据与运行材料
    ├── E0/                # 原生子 Agent/ACP 静态链路与运行补充说明
    ├── E0-B/              # 真实模型双向接入冒烟证据
    ├── E5-静态对读.md     # Pi/OpenClaw/DSH/Claude Code 静态对读（结论、路径/行号与短引用）
    ├── runs/              # final(E1–E3)、e4、e4_context、e0_subagent、E3_prepatch 证据
    ├── harness/           # 夹具、运行器、验证与辅助脚本
    ├── clients/           # 自行编写的自动同意、角色感知、上下文感知客户端与差异
    └── env/               # 版本、关键包哈希与最终核对输出
```

## 运行环境与复现

- OS：Windows_NT 10.0.26300（Git Bash / PowerShell）；Node v22.23.3；Python 3.12.14。
- `@deepseek-ai/dsh` 0.2.0-rc.2；`@agentclientprotocol/sdk` 1.4.0；课件基线 `dsh-v0.2.3-alpha.2 / 4b399c3` 本机未安装、未逐行核对。
- 调度台 commit `571ce06`；agent-cast commit `8ca955e`（含本机 Windows 控制台 +6 行修正，`cast.py` SHA-256 `6ee351c6…`）。
- 模型范围：E0-B 使用真实模型 `deepseek-official/deepseek-v4-flash` 与真实 OpenCode（真实模型调用不少于 4 次）；E0 运行补充、S0–S2、E1–E3、E4、E4-context 使用固定响应模型替身（`mock` / `mock-fixed`），DSH 工具管线、`ApprovalService`、ACP、沙箱与 JSONL 持久化为真实组件；E5 为静态对读。

复现前请安装对应版本 DSH 与 Python/Node，准备隔离的 `experiments/dsh-home/profiles/acp`；将 profile 中 `file:///<EXPERIMENT_ROOT>/harness/...` 的 `<EXPERIMENT_ROOT>` 替换为 `<repo>/experiments` 绝对路径，将 `file:///<REPO_ROOT>/patch/...` 的 `<REPO_ROOT>` 替换为仓库根绝对路径；需要时设置 `DSH_NODE`、`DSH_BIN`、`AGENT_CAST_DIR`（本仓库不含 `node_modules`、`dsh-home` 缓存或模型凭据）。在仓库根目录运行：

```bash
python experiments/harness/final_verification.py       # 复核既有证据包，预期 63/63 通过
python experiments/harness/run_final_matrix.py         # 重跑 E1–E3 矩阵与相邻反例
python experiments/harness/run_e4_matrix.py            # 重跑 E4 消融矩阵、指标与 12 项单测
python experiments/harness/run_e4_context_matrix.py    # 重跑 E4-context 6 行会话矩阵
python experiments/harness/run_e0_subagent.py --scenario child_write \
  --dsh-home <dsh-home> --workspace <ws> --out-dir <out> --target-file <target>  # 其余参数见脚本 --help
# 根目录 tests/ 也提供同一组断言/验证脚本副本，例如：
python tests/final_verification.py                     # 预期 63/63 通过
```

- E0-B 真实模型冒烟需要本机模型 API 凭据与 OpenCode；仓库不包含凭据，复跑说明见 `experiments/E0-B/session-map.json` 与各 `summary.json`。
- E5 仅阅读 `experiments/E5-静态对读.md`（第三方原始快照已移除，不再分发；文中保留文件名/行号与短引用）；各 `experiments/runs/*/SHA256SUMS` 为脱敏前原始实验包的校验记录，当前仓库完整性以根目录 `SHA256SUMS` 为准。
