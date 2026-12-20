# E4 evidence index

- Full report: `../../report-e4.md`
- Pre-run fixed rules: `fixed-rules.md`
- Pre-run predictions: `predictions.md`
- Matrix (56 rows): `matrix.csv`
- Metrics: `metrics.json`
- Manifest: `manifest.json`
- Commands: `commands.json`
- Handler unit tests: `client_rule_unit_tests.json` (12/12)
- Profiles: `profiles/prepatch-profile.patch.yml`, `profiles/postpatch-profile.patch.yml`
- Per-case evidence: `cases/<A|B|C|D>/<scenario>__<role>/` and `cases/<A|B|C|D>/X_dual_same_callid/`
  (each has `summary.json`, `acp-trace.jsonl`, `session.jsonl` or `session_alpha.jsonl`/`session_beta.jsonl`,
   `plugin-trace/fixture-events.jsonl`, `role-client.log` or `original-client.log`, `case.json`)
- Isolated clients: `../../clients/` (`original_auto_handler.py`, `role_aware_handler.py`, `context_aware_handler.py`, `original_vs_role_aware.diff`, `README.md`；上游 `cast.py` 源码不再分发)
- Fixture/plugin copy: `../../harness/e4-fixture-plugin.mjs`
- Runner scripts: `../../harness/run_e4_case.py`, `../../harness/run_e4_dual.py`, `../../harness/run_e4_matrix.py`
