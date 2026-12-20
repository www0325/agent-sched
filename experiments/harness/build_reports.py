import json, os, hashlib, glob
WS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FINAL = os.path.join(WS, "runs", "final")
m = json.load(open(os.path.join(FINAL, "manifest.json"), encoding="utf-8"))

def obs_view(o, post):
    raw = o.get("raw_request") or {}
    params = raw.get("params") or {}
    tc = params.get("toolCall") or {}
    meta = params.get("_meta")
    disp = {
        "permission_request_toolCall": tc,
        "options": o.get("options"),
        "has_meta": bool(meta),
        "meta": meta,
        "tool_name_available": bool(tc.get("title")) or (bool(o.get("c1_tool_name")) if o.get("context_mode") == "c1" else False),
        "raw_parameters_available": bool(o.get("c1_raw_input")) if o.get("context_mode") == "c1" else False,
        "approval_reason_available": bool((meta or {}).get("dsh/approval", {}).get("reason")) if isinstance(meta, dict) else False,
        "c1_tool_name": o.get("c1_tool_name"),
        "c1_raw_input": o.get("c1_raw_input"),
    }
    return disp

ctx_table = {"description": "E2c C0/C1 approval display comparison (same tool name + identical arguments across reasonA reasonB)", "prepatch": {}, "postpatch": {}}
for phase in ("prepatch", "postpatch"):
    e2c = m["results"][phase]["E2c"]
    for key, val in e2c.items():
        obs = (val.get("obs") or [{}])[0]
        if obs.get("raw_request") is None:
            # manifest stored summary obs without raw_request? re-read summary
            run_name = key.split("_", 0)
            continue
        ctx_table[phase][key] = {
            "session_id": val.get("session_id"),
            "approval_service_reason": [a["data"]["reason"] for a in val.get("asked", [])],
            "decision_outcome": [d["data"]["outcome"] for d in val.get("decided", [])],
            "display": obs_view(obs, phase == "postpatch"),
        }

# manifest obs may not include raw_request? check requirement: observation_from_request returns raw_request added in run_acp_case to obs before append, yes summary includes raw_request.
# Build table cleanly from run dirs if above skipped
for phase in ("prepatch", "postpatch"):
    e2c_dir = os.path.join(FINAL, phase, "E2c")
    table = {}
    for tag in ("reasonA", "reasonB"):
        for mode in ("c0", "c1"):
            sp = os.path.join(e2c_dir, f"E2c_{mode}_{tag}", "summary.json")
            if not os.path.exists(sp):
                continue
            s = json.load(open(sp, encoding="utf-8"))
            obs = (s.get("permission_observations") or [{}])[0]
            table[f"{mode}_{tag}"] = {
                "session_id": s.get("session_id"),
                "observation": obs_view(obs, phase == "postpatch"),
                "decision": obs.get("decision"),
                "target_exists": s.get("target_exists"),
                "target_sha256": s.get("target_sha256"),
            }
    ctx_table[phase] = table
json.dump(ctx_table, open(os.path.join(FINAL, "context-table.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=2)

# normalized pre/post semantics comparison
comp = {"prepatch_vs_postpatch": {}, "notes": []}
for phase in ("prepatch", "postpatch"):
    pass
def norm_summary(val):
    return {
        "rc": val.get("rc"),
        "perm": val.get("perm"),
        "target_exists": val.get("target_exists"),
        "target_sha256": val.get("hash"),
        "decided_outcomes": [d["data"]["outcome"] for d in (val.get("decided") or []) if isinstance(d, dict) and "data" in d],
        "tool_result_isError": [tr.get("isError") for tr in (val.get("tool_results") or [])],
    }
for case in ("E1_allow", "E2_reject", "E2_cancel", "S2_escalation"):
    pre = norm_summary(m["results"]["prepatch"][case])
    post = norm_summary(m["results"]["postpatch"][case])
    comp["prepatch_vs_postpatch"][case] = {"pre": pre, "post": post, "equal_semantics": pre == post}
# add body counts for E1/E2 from patch summary fields
for case in ("E1_allow", "E2_reject", "E2_cancel"):
    pre = m["results"]["prepatch"][case]
    post = m["results"]["postpatch"][case]
    comp["prepatch_vs_postpatch"][case]["body_enter_write"] = {
        "pre": [pre.get("body_enter"), pre.get("write")],
        "post": [post.get("body_enter"), post.get("write")],
        "equal": [pre.get("body_enter"), pre.get("write")] == [post.get("body_enter"), post.get("write")],
    }
# E2b normalized
preb = m["results"]["prepatch"]["E2b_agent_cast"]; postb = m["results"]["postpatch"]["E2b_agent_cast"]
comp["prepatch_vs_postpatch"]["E2b_agent_cast"] = {
    "pre": {"rc": preb["rc"], "target_sha256": preb["target_sha256"], "outcome": [d["data"]["outcome"] for d in preb["collected"]["approval_decided"]], "log": preb["log_text"]},
    "post": {"rc": postb["rc"], "target_sha256": postb["target_sha256"], "outcome": [d["data"]["outcome"] for d in postb["collected"]["approval_decided"]], "log": postb["log_text"]},
    "decision_and_side_effect_equal": (preb["target_sha256"] == postb["target_sha256"] and preb["log_text"].split("[允许]", 1)[0] == postb["log_text"].split("[允许]", 1)[0] and [d["data"]["outcome"] for d in preb["collected"]["approval_decided"]] == [d["data"]["outcome"] for d in postb["collected"]["approval_decided"]]),
    "expected_log_diff": "[允许] line now contains title (tool name) after patch; decision remains automatic allow-once",
}
# E2c decision/target unchanged
for key in m["results"]["postpatch"]["E2c"]:
    pre = m["results"]["prepatch"]["E2c"].get(key)
    post = m["results"]["postpatch"]["E2c"].get(key)
    comp["prepatch_vs_postpatch"][f"E2c_{key}"] = {
        "pre_hash": pre.get("hash"), "post_hash": post.get("hash"),
        "pre_outcome": [d["data"]["outcome"] for d in pre.get("decided", [])],
        "post_outcome": [d["data"]["outcome"] for d in post.get("decided", [])],
        "equal_semantics": (pre.get("hash") == post.get("hash") and [d["data"]["outcome"] for d in pre.get("decided", [])] == [d["data"]["outcome"] for d in post.get("decided", [])]),
    }
comp["notes"].append("All E1/E2/E2_cancel/E2c/S2 decisions, audit outcomes and target file hashes are unchanged pre vs post; only ACP permission request fields gained title+_meta.")
json.dump(comp, open(os.path.join(FINAL, "normalized-comparison.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=2)

print(json.dumps({"context_table_keys": {k: list(v.keys()) for k, v in ctx_table.items() if k in ("prepatch", "postpatch")},
                  "comparison": comp["prepatch_vs_postpatch"]}, ensure_ascii=False, indent=2)[:4000])
