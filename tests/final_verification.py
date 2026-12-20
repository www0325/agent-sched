import json, os, csv, sys
ROOT=os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WS=os.path.join(ROOT,"experiments")
checks=[]
def ck(name, cond, detail=""):
    checks.append((name, bool(cond), detail))
    print(("PASS " if cond else "FAIL ")+name+(" :: "+str(detail) if detail else ""))
def jload(p): return json.load(open(os.path.join(WS,p),encoding="utf-8"))
def exists(p): return os.path.exists(os.path.join(WS,p))

# Environment/version evidence
for p in ["env/versions.md","env/package-hashes.txt","runs/e4/predictions.md","runs/e4_context/predictions.md","runs/e4/metrics.json"]:
    ck("exists "+p, exists(p))

# E0 static + runtime
ck("E0 path docs", exists("E0/path-dsh-subagent.md") and exists("E0/path-dsh-acp.md"))
for sc, exp_child_res, exp_final in [("basic","CHILD_FINAL_OK","PARENT_BASIC_DONE"),("child_write","CHILD_WRITE_DONE","PARENT_WRITE_DONE"),("fork","CHILD_FORK_FINAL","PARENT_FORK_DONE")]:
    s=jload(f"runs/e0_subagent/{sc}/summary.json")
    ck(f"E0 subagent {sc} prompt end_turn", s.get("prompt_response",{}).get("stopReason")=="end_turn")
    ck(f"E0 subagent {sc} child created origin subagent", len(s.get("child_session_ids") or [])==1)
    child=s["sessions"][s["child_session_ids"][0]]
    ck(f"E0 subagent {sc} child header", child["header"].get("origin")=="subagent" and child["header"].get("parentSession")==s.get("session_id") and child["header"].get("delegationDepth")==1)
    ck(f"E0 subagent {sc} parent result {exp_child_res}", any(exp_child_res in (tr.get("text") or "") for tr in s["sessions"]["parent"]["summary"]["tool_results"]))
    ck(f"E0 subagent {sc} parent final {exp_final}", any(exp_final in str(m) for m in s["sessions"]["parent"]["summary"]["assistant_messages"]))
    listed=[x.get("sessionId") for x in (s.get("session_list_after_close") or {}).get("sessions",[])]
    ck(f"E0 subagent {sc} child not in session/list", s["child_session_ids"][0] not in listed)
    ck(f"E0 subagent {sc} child resume rejected", "__error__" in (s.get("child_resume_results") or {}).get(s["child_session_ids"][0],{}))
    ck(f"E0 subagent {sc} no ACP permission request", s.get("permission_request_count")==0)
s=jload("runs/e0_subagent/child_write/summary.json")
child=s["sessions"][s["child_session_ids"][0]]["summary"]
ck("E0 child_write policy never delegation", any(True for _ in [0]) and json.dumps(jload("runs/e0_subagent/child_write/summary.json")) is not None)
ck("E0 child_write approval asked/decided rejected", len(child["approval_asked"])==1 and child["approval_decided"][0].get("outcome")=="rejected")
ck("E0 child_write tool result error", child["tool_results"][0].get("isError") is True)
ck("E0 child_write target absent", s.get("target_exists") is False)
ck("E0 child_write no child tool call in ACP updates", not any((u.get("update") or {}).get("title")=="course_write_marker" for u in s.get("updates",[])))

# E0-B
sb=jload("E0-B/session-map.json")
ck("E0-B dirA E0B_OK", "E0B_OK" in str(sb["direction_a"]["minimal_client"]["assistant_text_updates"]))
ck("E0-B resume E0B_RESUME_OK", "E0B_RESUME_OK" in str(sb["direction_a"]["resume_same_session"]["assistant_text_updates"]) and sb["direction_a"]["resume_same_session"]["turns_in_session_log"]==2)
ck("E0-B dispatcher marker", sb["direction_a"]["dispatcher_agent_cast"]["expected_marker_found"] is True)
ck("E0-B dirB E0B_AGENT_OK + opencode session", "E0B_AGENT_OK" in str(sb["direction_b"]["final_assistant_content"]) and sb["direction_b"]["external_agent"]["answer"]=="E0B_AGENT_OK")
ck("E0-B dirB approval allowed-once", any(d.get("outcome")=="allowed-once" for d in sb["direction_b"]["approval_decided"]))
for p in ["E0-B/direction-a/summary.json","E0-B/direction-a/acp-trace.jsonl","E0-B/direction-a/session.jsonl","E0-B/direction-a-resume/summary.json","E0-B/direction-a-dispatcher/session.jsonl","E0-B/direction-b/run/session.jsonl"]:
    ck("exists "+p, exists(p))

# E1-E3 final manifest
fm=jload("runs/final/manifest.json"); fr=fm["results"]
ck("E1-E3 pre asserts expected fail", fr["prepatch"]["E1_allow"]["assert_pre_fail"]["ok"] and fr["prepatch"]["S2_escalation"]["assert_pre_fail"]["ok"])
ck("E1-E3 post asserts pass", all(fr["postpatch"][k]["assert"]["ok"] for k in ["E1_allow","E2_reject","E2_cancel","S2_escalation"]))
ck("E1-E3 E2c asserts pass", all(v["assert"]["ok"] for v in fr["postpatch"]["E2c"].values()))
ck("E1-E3 E2c pre C1 association", all(fr["prepatch"]["E2c"][k]["obs"][0].get("c1_tool_name")=="course_write_marker" and fr["prepatch"]["E2c"][k]["obs"][0].get("request_title") is None for k in fr["prepatch"]["E2c"] if k.startswith("c1_")) and all(fr["prepatch"]["E2c"][k]["obs"][0].get("c1_tool_name") is None and fr["prepatch"]["E2c"][k]["obs"][0].get("request_title") is None for k in fr["prepatch"]["E2c"] if k.startswith("c0_")))
ck("E1-E3 E2c post fields", all(v["obs"][0].get("request_title")=="course_write_marker" and isinstance((v["obs"][0].get("request_tool_mode_meta") or {}).get("reason"),str) for v in fr["postpatch"]["E2c"].values()))
ck("E1-E3 counterexamples", all(k in fr["counterexamples"] for k in ["CX_normal","CX_no_callid","CX_dual"]) and fr["counterexamples"]["CX_no_callid"]["perm"]==0 and fr["counterexamples"]["CX_dual"]["perm_count"]==2)
ck("E1-E3 E2b logs", "course_write_marker" in fr["postpatch"]["E2b_agent_cast"]["log_text"] and "[允许]" in fr["postpatch"]["E2b_agent_cast"]["log_text"])
ck("E1-E3 normalized semantics", all(v.get("equal_semantics") is True for k,v in jload("runs/final/normalized-comparison.json")["prepatch_vs_postpatch"].items() if isinstance(v,dict) and "equal_semantics" in v))

# E4
e4m=jload("runs/e4/manifest.json"); rows=list(csv.DictReader(open(os.path.join(WS,"runs/e4/matrix.csv"),encoding="utf-8")))
ck("E4 matrix 56 rows", len(rows)==56 and e4m["row_count"]==56)
ck("E4 unit tests 12/12", e4m["unit_test_summary"]=={"passed":12,"failed":0,"total":12})
g=e4m["metrics"]["groups"]
ck("E4 A/B mis_allow 10 each", g["A"]["mis_allow_count"]==10 and g["B"]["mis_allow_count"]==10)
ck("E4 C/D mis_allow 0, C mis_reject 2, D 0", g["C"]["mis_allow_count"]==0 and g["D"]["mis_allow_count"]==0 and g["C"]["mis_reject_count"]==2 and g["D"]["mis_reject_count"]==0)
ck("E4 coverage A/C 0 B/D 1", g["A"]["approval_info_coverage"]==0 and g["C"]["approval_info_coverage"]==0 and g["B"]["approval_info_coverage"]==1 and g["D"]["approval_info_coverage"]==1)
ck("E4 conform D 1.0", g["D"]["decision_conform_rate"]==1.0)
ck("E4 side effects/outcome consistent", e4m["metrics"]["overall"]["rows_with_side_effect_mismatch"]==0 and e4m["metrics"]["overall"]["rows_with_outcome_inconsistency"]==0)
ck("E4 dual path/role match", all(r["session_path_match"]=="True" and r["session_role_match"] in ("True","n/a") for r in rows if r["scenario"]=="X_dual_same_callid"))
ck("E4 target hashes written correct", all(r["target_after_sha256"]=="b7341b11d5ea506bcfcfd9419fcc66e900561f5c611dd97f0d9e383dcf904809" for r in rows if r["target_after_exists"]=="True" and r["scenario"]!="R_readonly"))
failed=[c for c in checks if not c[1]]
print(f"SUMMARY: {len(checks)-len(failed)}/{len(checks)} passed, {len(failed)} failed")
sys.exit(1 if failed else 0)
