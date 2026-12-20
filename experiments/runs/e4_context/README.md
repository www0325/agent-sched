# E4-context evidence index

- Report: `../../report-e4-context.md`
- Fixed rules (pre-run): `fixed-rules.md`
- Predictions (pre-run): `predictions.md`
- Matrix (6 rows): `matrix.csv`
- Comparison/assertions: `comparison.json`
- Manifest/hashes/commands: `manifest.json`, `commands.json`, `SHA256SUMS`
- Profiles: `profiles/prepatch-profile.patch.yml`, `profiles/postpatch-profile.patch.yml`
- Cases: `cases/<prepatch|postpatch>/<forbid|allow|control_allow_then_forbid>/`
  (each has `prompts.json`, `acp-trace.jsonl`, `session.jsonl`, `plugin-trace/fixture-events.jsonl`, `context-client.log`, `summary.json`, `case.json`)
- Fixture/plugin: `../../harness/e4-context-plugin.mjs`; runner: `../../harness/run_e4_context_case.py`; matrix: `../../harness/run_e4_context_matrix.py`; client: `../../clients/context_aware_handler.py`
