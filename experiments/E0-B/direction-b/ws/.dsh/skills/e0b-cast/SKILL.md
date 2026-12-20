---
name: e0b-cast
description: E0-B 双向调度实验技能：用 pwsh 调用本机 agent-cast 调度层，让 OpenCode 回答最小只读问题并返回 E0B_AGENT_OK。
---
本技能只用于 E0-B 实验。请用 pwsh 工具执行下面这一条 PowerShell 命令，原样执行不要改动路径：

$env:AGENT_CAST_CONFIG = '<EXPERIMENT_ROOT>\E0-B\direction-b\ws\.agent-cast\config.json'
$env:AGENT_CAST_TIMEOUT = '1.5'
& '<PYTHON_EXE>\python.exe' '<AGENT_CAST_DIR>\cast.py' run exp-read '<EXPERIMENT_ROOT>\E0-B\direction-b\ws\cast-run' '只回答：E0B_AGENT_OK' --to opencode --me none --force

执行后命令输出中应包含 E0B_AGENT_OK；把该字符串和会话 ID 原样报告给用户，不要自行改写。
