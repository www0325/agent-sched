# 第三方来源与许可声明（NOTICE）

本仓库的原创实验代码、报告与文档采用根目录 `LICENSE` 中的 MIT 许可证（版权人匿名署名为 `Anonymous Course Project Contributors`）。第三方项目、源码与文档的来源、版本及再分发状态如下；除 `patch/dsh-acp/`、`patch/dsh-acp-orig/` 中保留的隔离文件外，本仓库不再分发任何第三方大段源码或文档快照。

## 1. DeepSeek Harness（DSH）

- 来源：`deepseek-ai/deepseek-harness`，https://github.com/deepseek-ai/deepseek-harness；本机使用版本 `@deepseek-ai/dsh` 0.2.0-rc.2。
- 许可证：MIT License（`Copyright (c) 2026 DeepSeek`）；许可证原文随 `patch/dsh-acp/LICENSE` 保留。
- 再分发状态：`patch/dsh-acp/` 与 `patch/dsh-acp-orig/` 保留 `dsh-acp` 的隔离副本、补丁 diff 与类型定义，用于复现最小补丁；未改动全局安装包。其余 DSH 包仅以名称/版本和短引用出现，不随本仓库分发。

## 2. Pi Agent Core

- 来源：`earendil-works/pi`，https://github.com/earendil-works/pi；版本 v1.6.0，提交 `faac585884ae2c013a6b1400f3e9e77f10b34bac`。
- 许可证状态：本仓库未包含 Pi 的 LICENSE 文本，也未重新分发其源码；仅 `experiments/E5-静态对读.md` 保留静态阅读结论、文件名/行号与短引用。完整许可条款以上游仓库为准。
- 再分发状态：原 `experiments/E5-素材/pi/` 快照已删除。

## 3. OpenClaw Agent Core

- 来源：`openclaw/openclaw`，https://github.com/openclaw/openclaw；版本 v2026.11.7，提交 `e31bbf056de321127988ec5c1a36ff1b59297de0`。
- 许可证状态：本仓库未包含 OpenClaw 的 LICENSE 文本，也未重新分发其源码；仅 `experiments/E5-静态对读.md` 保留静态阅读结论、文件名/行号与短引用。完整许可条款以上游仓库为准。
- 再分发状态：原 `experiments/E5-素材/openclaw/` 快照已删除。

## 4. agent-cast

- 来源：`KKKKhazix/khazix-skills` 的 `agent-cast`，https://github.com/KKKKhazix/khazix-skills/tree/main/agent-cast；上游基线 `9274b64`，本机对照版本 `8ca955e78bd791cf8a4ba7ccb24d9edca396da67`（另含 +6 行 Windows 控制台修正）。
- 许可证状态：本仓库未包含上游仓库的 LICENSE 文本；原只读对照副本 `cast.py` 已删除，不再分发上游源码。`experiments/clients/` 下的 `original_auto_handler.py`、`role_aware_handler.py`、`context_aware_handler.py` 为本项目自行编写的隔离测试客户端。
- 再分发状态：`experiments/clients/upstream_cast.py` 已删除；仅保留行为对照说明与短引用。

## 5. Claude Code Hooks 文档

- 来源：Anthropic 官方文档 https://code.claude.com/docs/en/hooks.md（抓取快照日期 2026-12-18，文档未标注整体版本号；部分字段注明最低版本）。
- 许可证/版权状态：Claude Code 源码不公开；官方文档版权归 Anthropic 所有。本仓库未再分发其完整文档快照，仅 `experiments/E5-静态对读.md` 保留事实性结论、短引用与行号；具体条款以官方文档与 Anthropic 网站为准。
- 再分发状态：原 `experiments/E5-素材/claude-code/` 快照已删除。

## 6. 其他

- Agent Client Protocol（ACP）规范与 `@agentclientprotocol/sdk` 1.4.0：https://agentclientprotocol.com；仅引用协议名称、版本与链接。
- 其他项目名称、协议名称与商标归各自权利人所有。
- `experiments/E5-静态对读.md` 中出现的源码文件名、行号与短引用用于说明静态对读结论，不构成对第三方完整源码/文档的再分发。
