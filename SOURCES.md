# 来源与版本（SOURCES）

本仓库整理本人实验代码、证据与报告；未复制其他同学的报告文字、代码或实验数据。除 `patch/dsh-acp/` 与 `patch/dsh-acp-orig/` 中按 DeepSeek Harness MIT 许可证保留的隔离补丁/对照文件（许可证见 `patch/dsh-acp/LICENSE`）外，本仓库不再分发第三方源码或文档快照；对 Pi、OpenClaw、agent-cast、Claude Code 等仅保留静态对读结论、文件名/行号与短引用。完整第三方许可状态见 `NOTICE.md`。

## 主要项目与协议

| 对象 | 版本/基线 | 来源 |
|---|---|---|
| DeepSeek Harness（DSH） | `@deepseek-ai/dsh` 0.2.0-rc.2（本机 npm 安装，含 `dsh-acp`、`dsh-tools`、`dsh-user-approval`、`dsh-sandbox`、`dsh-session-persistence-jsonl`、`dsh-subagent*` 等 0.2.0-rc.2 子包） | https://github.com/deepseek-ai/deepseek-harness（MIT，见 `patch/dsh-acp/LICENSE` 与 `NOTICE.md`） |
| Agent Client Protocol（ACP） | `@agentclientprotocol/sdk` 1.4.0 | https://agentclientprotocol.com |
| 多 Agent 调度台 | commit `571ce062586296b7e80b6efbd3ace49cef55b660` | 本人前期开发仓库（本仓库不包含其完整源码） |
| agent-cast | 上游基线 `9274b64`；本机 commit `8ca955e78bd791cf8a4ba7ccb24d9edca396da67`（另含 +6 行 Windows 控制台修正） | https://github.com/KKKKhazix/khazix-skills/tree/main/agent-cast（上游源码不再随本仓库分发） |
| 课程参考基线 | `dsh-v0.2.3-alpha.2 / 4b399c3`（课件对照，本机未安装、未逐行核对） | 课程材料 |

## E5 静态对读材料

以下系统仅用于 `experiments/E5-静态对读.md` 的静态阅读与结论；原 `experiments/E5-素材/` 第三方快照已移除，不在本仓库分发。

| 系统 | 版本/提交 | 来源与引用方式 |
|---|---|---|
| Pi Agent Core | v1.6.0, `faac585884ae2c013a6b1400f3e9e77f10b34bac` | https://github.com/earendil-works/pi ；仅保留结论、文件名/行号与短引用 |
| OpenClaw Agent Core | v2026.11.7, `e31bbf056de321127988ec5c1a36ff1b59297de0` | https://github.com/openclaw/openclaw ；仅保留结论、文件名/行号与短引用 |
| DSH 工具管线/ACP（课件基线快照） | `dsh-v0.2.3-alpha.2`, `4b399c39a6d1479cd84ca591b4d7c88e24d38a96` | https://github.com/deepseek-ai/deepseek-harness ；仅保留结论、文件名/行号与短引用 |
| Claude Code Hooks Reference | 官方文档快照，抓取日期 2026-12-18（文档未标注整体版本号） | https://code.claude.com/docs/en/hooks.md ；仅保留结论、短引用与行号 |

## 说明

- 报告 `report.pdf` 中的微信文章、协议规范、项目仓库 URL 已列在报告参考文献中。
- `patch/dsh-acp/` 与 `patch/dsh-acp-orig/` 为 DSH `dsh-acp` 的隔离副本，仅用于补丁与对照，不修改本机全局安装包；其许可见 `patch/dsh-acp/LICENSE`。
- E5 结论仅来自上述公开源码与官方文档的静态对读，不表示已运行 Pi、OpenClaw 或 Claude Code。
- 第三方来源、版本/commit、许可证状态与未分发快照说明详见 `NOTICE.md`。
