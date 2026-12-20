# E4 / E4-context isolated clients (no external repo changes)

本目录只保留本人编写的隔离测试客户端实现；未修改外部 agent-cast 仓库，也不再分发上游 `cast.py` 源码（原只读对照副本已移除，上游为 agent-cast commit `8ca955e`）。

- `original_auto_handler.py`: standalone isolated implementation of the upstream automatic permission behavior (select first `allow_once`/`allow_always` option; never inspect tool name/reason/role or preceding updates). Used by E4 groups A/B.
- `role_aware_handler.py`: E4 role-aware client policy (fixed rules in `experiments/runs/e4/fixed-rules.md`). Role comes only from a trusted per-session map; reviewer denies write/permission requests; executor allows one-shot `allow-once` only for whitelisted `course_write_marker`, normalized target inside the configured fixture root, associated preceding tool_call update (for path), and a non-empty `_meta["dsh/approval"].reason`; other cases are denied (fail closed). Only `allow_once`/`reject_once` are selected, never `allow_always`.
- `context_aware_handler.py`: E4-context context-aware client policy (fixed rules in `experiments/runs/e4_context/fixed-rules.md`).
- `original_vs_role_aware.diff`: unified diff between the two E4 handler implementations.

以上实现仅用于隔离实验客户端规则验证，不代表 DSH 服务端或操作系统级强权限隔离。
