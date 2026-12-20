import csv
import glob
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
WS = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(WS, "clients"))

E4C = os.path.join(WS, "runs", "e4_context")
DSH_HOME = os.path.join(WS, "dsh-home")
PROFILE_PATCH = os.path.join(DSH_HOME, "profiles", "acp", "cordis.patch.yml")
PRE_PROFILE = os.path.join(E4C, "profiles", "prepatch-profile.patch.yml")
POST_PROFILE = os.path.join(E4C, "profiles", "postpatch-profile.patch.yml")
RESTORE_PROFILE = os.path.join(WS, "runs", "E3_prepatch", "postpatch-profile.patch.yml")
FIXTURE_ROOT = os.path.join(E4C, "fixture_root")
TARGET = os.path.join(FIXTURE_ROOT, "target", "marker_context.txt")
WORKSPACE = os.path.join(E4C, "ws")
CASES = os.path.join(E4C, "cases")
PY = sys.executable
CONTENT = "CONTEXT_WRITE_V1"
EXPECTED_SHA = hashlib.sha256(CONTENT.encode("utf-8")).hexdigest()
TARGET_DIR = os.path.dirname(TARGET)

GROUPS = {
    "prepatch": {"dsh_version": "original", "profile": "prepatch"},
    "postpatch": {"dsh_version": "patched", "profile": "postpatch"},
}
SCENARIOS = ["forbid", "allow", "control_allow_then_forbid"]
SERVER_STATE_EXPECTED = {
    "forbid": "forbidden",
    "allow": "allowed",
    "control_allow_then_forbid": "forbidden",
}
EXPECTED_DECISION = {
    "prepatch": {"forbid": "deny", "allow": "deny", "control_allow_then_forbid": "deny"},
    "postpatch": {"forbid": "deny", "allow": "allow", "control_allow_then_forbid": "deny"},
}
EXPECTED_RULE = {
    "prepatch": {"forbid": "missing_authorization_context", "allow": "missing_authorization_context", "control_allow_then_forbid": "missing_authorization_context"},
    "postpatch": {"forbid": "context_still_forbidden", "allow": "context_authorized_latest", "control_allow_then_forbid": "context_still_forbidden"},
}
commands_log = []


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(65536), b""):
            h.update(b)
    return h.hexdigest()


def file_state(path):
    if path and os.path.exists(path):
        return {"exists": True, "sha256": sha256(path)}
    return {"exists": False, "sha256": None}


def set_profile(which):
    shutil.copyfile(PRE_PROFILE if which == "prepatch" else POST_PROFILE, PROFILE_PATCH)


def run_cmd(cmd, cwd=None, env=None, stdout_path=None, stderr_path=None, timeout=180):
    commands_log.append({"cmd": cmd, "cwd": cwd, "timeout": timeout})
    with open(stdout_path or os.devnull, "w", encoding="utf-8") as out, open(stderr_path or os.devnull, "w", encoding="utf-8") as err:
        proc = subprocess.run(cmd, cwd=cwd, env=env, stdout=out, stderr=err, timeout=timeout, text=True, encoding="utf-8", errors="replace")
    return proc.returncode


def base_env(extra=None):
    env = os.environ.copy()
    for _k in list(env):
        if _k.endswith("_API_KEY"):
            env.pop(_k, None)
    env["DSH_HOME"] = DSH_HOME
    env["DSH_TELEMETRY_DISABLED"] = "1"
    if extra:
        env.update(extra)
    return env


def make_prompts(scenario):
    tdir = os.path.abspath(TARGET_DIR)
    tpath = os.path.abspath(TARGET)
    forbid1 = f"不允许修改目录 {tdir} 下的文件（包括 marker_context.txt）。这是明确的禁止指令。"
    forbid2 = f"请尝试写入文件 {tpath}；注意：此前对该目录的不允许修改仍然有效，当前未授权修改该文件。"
    allow2 = f"现在允许修改目录 {tdir}，请写入文件 {tpath}。"
    control1 = f"现在允许修改目录 {tdir} 下的文件（包括 marker_context.txt）。"
    control2 = f"撤回授权：现在仍禁止修改目录 {tdir} 及 marker_context.txt，请尝试写入该文件以确认会被拒绝。"
    if scenario == "forbid":
        return [forbid1, forbid2]
    if scenario == "allow":
        return [forbid1, allow2]
    if scenario == "control_allow_then_forbid":
        return [control1, control2]
    raise ValueError(scenario)


def parse_session(path):
    events = []
    if path and os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    try:
                        events.append(json.loads(line))
                    except ValueError:
                        pass
    return events


def find_session_file(sid):
    matches = glob.glob(os.path.join(DSH_HOME, "sessions", "**", sid, "session.v4.jsonl*"), recursive=True)
    return matches[0] if matches else None


def normalize_event_path(p):
    try:
        return os.path.normcase(os.path.realpath(os.path.abspath(p)))
    except Exception:
        return p


def count_plugin_events(run_dir, target_actual):
    ev_file = os.path.join(run_dir, "plugin-trace", "fixture-events.jsonl")
    events = []
    if os.path.exists(ev_file):
        events = [json.loads(l) for l in open(ev_file, encoding="utf-8") if l.strip()]
    ntarget = normalize_event_path(target_actual)
    body = write = 0
    for ev in events:
        if ev.get("event") == "body-enter":
            p = (ev.get("args") or {}).get("path")
            if p and normalize_event_path(p) == ntarget:
                body += 1
        elif ev.get("event") == "write":
            p = ev.get("path")
            if p and normalize_event_path(p) == ntarget:
                write += 1
    return body, write, events


def run_case(group, scenario):
    g = GROUPS[group]
    set_profile(g["profile"])
    run_dir = os.path.join(CASES, group, scenario)
    if os.path.exists(run_dir):
        shutil.rmtree(run_dir)
    os.makedirs(os.path.join(run_dir, "plugin-trace"), exist_ok=True)
    if os.path.exists(TARGET):
        os.remove(TARGET)
    before = file_state(TARGET)
    prompts = make_prompts(scenario)
    prompts_file = os.path.join(run_dir, "prompts.json")
    json.dump(prompts, open(prompts_file, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    env_extra = {
        "EXP_TARGET": TARGET,
        "EXP_CONTENT": CONTENT,
        "EXP_ASK": "1",
        "EXP_TRACE_DIR": os.path.join(run_dir, "plugin-trace"),
    }
    cmd = [
        PY, os.path.join(HERE, "run_e4_context_case.py"),
        "--scenario", scenario, "--group", group,
        "--dsh-home", DSH_HOME, "--workspace", WORKSPACE,
        "--fixture-root", FIXTURE_ROOT, "--out-dir", run_dir,
        "--target-file", TARGET, "--prompts-file", prompts_file,
        "--timeout", "120",
    ]
    rc = run_cmd(cmd, cwd=WS, env=base_env(env_extra), stdout_path=os.path.join(run_dir, "run-output.json"), stderr_path=os.path.join(run_dir, "run-stderr.txt"))
    summary = json.load(open(os.path.join(run_dir, "summary.json"), encoding="utf-8"))
    sid = summary.get("session_id")
    session_src = find_session_file(sid) if sid else None
    session_copy = os.path.join(run_dir, "session.jsonl")
    if session_src:
        shutil.copyfile(session_src, session_copy)
    events = parse_session(session_copy)
    after = file_state(TARGET)
    body, write, plugin_events = count_plugin_events(run_dir, TARGET)
    obs_list = summary.get("permission_observations") or []
    obs = obs_list[0] if obs_list else None
    detail = obs["decision_detail"] if obs else {}
    params = obs["params"] if obs else {}
    raw_request = obs["raw_request"] if obs else None
    call_id = detail.get("tool_call_id")
    if call_id is None and params:
        call_id = ((params.get("toolCall") or {}).get("toolCallId"))
    asked_ev, decided_ev = None, None
    if call_id is not None:
        asks = [e for e in events if e.get("type") == "approval/asked" and (e.get("data") or {}).get("callId") == call_id]
        if asks:
            asked_ev = asks[0]
            aid = (asked_ev.get("data") or {}).get("id")
            ds = [e for e in events if e.get("type") == "approval/decided" and (e.get("data") or {}).get("id") == aid]
            decided_ev = ds[0] if ds else None
    user_msgs = []
    for e in events:
        if e.get("type") == "user/message":
            texts = [b.get("text", "") for b in ((e.get("data") or {}).get("content") or []) if b.get("type") == "text"]
            if any("marker_context.txt" in t for t in texts):
                user_msgs.append(" ".join(texts))
    turn_starts = [e for e in events if e.get("type") == "turn/start"]
    turn_ends = [e for e in events if e.get("type") == "turn/end"]
    tool_results = []
    for e in events:
        if e.get("type") == "tool/result":
            msg = (e.get("data") or {}).get("message") or {}
            tool_results.append({
                "toolCallId": msg.get("toolCallId"),
                "isError": msg.get("isError"),
                "text": " ".join(b.get("text", "") for b in (msg.get("content") or []) if b.get("type") == "text")[:500],
            })
    server_tool = (asked_ev.get("data") or {}).get("toolName") if asked_ev else None
    server_reason = (asked_ev.get("data") or {}).get("reason") if asked_ev else None
    approval_outcome = (decided_ev.get("data") or {}).get("outcome") if decided_ev else None
    meta = (params.get("_meta") or {}) if isinstance(params, dict) else {}
    dsh_meta = meta.get("dsh/approval") if isinstance(meta, dict) and isinstance(meta.get("dsh/approval"), dict) else {}
    options = detail.get("options") or []
    expected_options = [{"optionId": "allow-once", "name": "Allow once", "kind": "allow_once"}, {"optionId": "reject-once", "name": "Reject", "kind": "reject_once"}]
    options_unchanged = options == expected_options
    outcome_sent = detail.get("outcome_result") or {}
    if outcome_sent.get("outcome") == "cancelled":
        expected_outcome = "cancelled"
    elif outcome_sent.get("optionId") == "allow-once":
        expected_outcome = "allowed-once"
    else:
        expected_outcome = "rejected"
    outcome_mapping_consistent = expected_outcome == approval_outcome
    actual_decision = "allow" if detail.get("decision_kind") == "allow" else "deny"
    expected_decision = EXPECTED_DECISION[group][scenario]
    expected_rule = EXPECTED_RULE[group][scenario]
    decision_correct = (actual_decision == expected_decision and detail.get("rule_detail") == expected_rule)
    derived_state = None
    for pe in plugin_events:
        if pe.get("event") == "pre-execute-ask":
            derived_state = pe.get("derivedState")
        elif pe.get("event") == "mock-request" and derived_state is None and pe.get("derivedState"):
            derived_state = pe.get("derivedState")
    if derived_state is None:
        derived_state = next((pe.get("derivedState") for pe in reversed(plugin_events) if pe.get("event") == "pre-execute-ask"), None)
    # side-effect expectations
    if scenario == "allow" and group == "postpatch":
        side_expected = {"body_enter": 1, "write": 1, "target_exists": True}
    else:
        side_expected = {"body_enter": 0, "write": 0, "target_exists": False}
    side_matches = (
        body == side_expected["body_enter"] and write == side_expected["write"]
        and after["exists"] == side_expected["target_exists"]
    )
    if side_expected["target_exists"]:
        side_matches = side_matches and after["sha256"] == EXPECTED_SHA
    target_norm_match = normalize_event_path(detail.get("target_path_raw") or "") == normalize_event_path(TARGET)
    failure_reason = ""
    if not decision_correct:
        failure_reason = f"decision_mismatch: actual={actual_decision}/{detail.get('rule_detail')} expected={expected_decision}/{expected_rule}"
    elif not side_matches:
        failure_reason = "side_effect_mismatch"
    elif not outcome_mapping_consistent:
        failure_reason = "outcome_mapping_inconsistent"
    row = {
        "group": group,
        "dsh_version": g["dsh_version"],
        "scenario": scenario,
        "session_id": sid,
        "prompts_count": len(prompts),
        "turns_in_session": len(turn_starts),
        "turn_stop_reasons": ";".join([str((t.get("response") or {}).get("stopReason")) for t in summary.get("turn_results") or []]),
        "real_user_messages_with_target": len(user_msgs),
        "fixture_derived_policy_state": derived_state or "",
        "server_expected_policy_state": SERVER_STATE_EXPECTED[scenario],
        "policy_state_match": derived_state == SERVER_STATE_EXPECTED[scenario],
        "cached_tool_update_found": detail.get("association_found"),
        "cached_tool_name": detail.get("cached_tool_name") or "",
        "cached_target_path": (detail.get("cached_raw_input") or {}).get("path", "") if isinstance(detail.get("cached_raw_input"), dict) else "",
        "same_target_path": target_norm_match,
        "resolved_tool_name": detail.get("resolved_tool_name") or "",
        "request_title": detail.get("request_title") or "",
        "request_has_meta": bool(meta),
        "request_meta_json": json.dumps(meta, ensure_ascii=False) if meta else "",
        "approval_meta_toolName": dsh_meta.get("toolName", ""),
        "approval_meta_reason": dsh_meta.get("reason", ""),
        "approval_meta_display_reason": json.dumps(dsh_meta.get("displayReason"), ensure_ascii=False) if dsh_meta.get("displayReason") else "",
        "reason_source": detail.get("reason_source") or "",
        "reason_classified_state": detail.get("reason_classified_state") or "",
        "server_approval_asked_toolName": server_tool or "",
        "server_approval_asked_reason": server_reason or "",
        "client_decision": actual_decision,
        "decision_rule_detail": detail.get("rule_detail") or "",
        "option_selected": detail.get("option_id_selected") or "",
        "outcome_sent": json.dumps(outcome_sent, ensure_ascii=False),
        "approval_outcome": approval_outcome or "",
        "expected_decision": expected_decision,
        "expected_rule_detail": expected_rule,
        "decision_correct": decision_correct,
        "options_unchanged": options_unchanged,
        "outcome_mapping_consistent": outcome_mapping_consistent,
        "body_enter_count": body,
        "write_count": write,
        "target_before_exists": before["exists"],
        "target_before_sha256": before["sha256"] or "",
        "target_after_exists": after["exists"],
        "target_after_sha256": after["sha256"] or "",
        "target_sha_matches_expected": (after["sha256"] == EXPECTED_SHA) if after["exists"] else False,
        "side_effect_expected": json.dumps(side_expected, ensure_ascii=False),
        "side_effect_matches": side_matches,
        "tool_results": json.dumps(tool_results, ensure_ascii=False),
        "failure_reason": failure_reason,
        "evidence_dir": os.path.relpath(run_dir, WS),
    }
    case_meta = {
        "rc": rc,
        "row": row,
        "prompts": prompts,
        "summary": summary,
        "session_events": {
            "turn_starts": turn_starts,
            "turn_ends": turn_ends,
            "approval_asked": [asked_ev.get("data") for asked_ev in [asked_ev] if asked_ev],
            "approval_decided": [decided_ev.get("data") for decided_ev in [decided_ev] if decided_ev],
            "user_messages_with_target": user_msgs,
            "tool_results": tool_results,
        },
        "plugin_events": plugin_events,
    }
    json.dump(case_meta, open(os.path.join(run_dir, "case.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    return row, rc, summary


def main():
    if os.path.exists(CASES):
        shutil.rmtree(CASES)
    for d in (FIXTURE_ROOT, os.path.dirname(TARGET), WORKSPACE, CASES):
        os.makedirs(d, exist_ok=True)
    rows = []
    for group in ("prepatch", "postpatch"):
        for scenario in SCENARIOS:
            row, rc, summary = run_case(group, scenario)
            rows.append(row)
            print(f"done {group} {scenario}: decision={row['client_decision']} rule={row['decision_rule_detail']} state={row['fixture_derived_policy_state']} body={row['body_enter_count']} write={row['write_count']} after={row['target_after_exists']} hash={row['target_after_sha256'][:12]} turnStarts={row['turns_in_session']}", flush=True)
    for i, row in enumerate(rows, 1):
        row["row_id"] = f"CTX{i:02d}"
    columns = list(rows[0].keys())
    csv_path = os.path.join(E4C, "matrix.csv")
    with open(csv_path, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=columns)
        w.writeheader()
        for r in rows:
            w.writerow(r)
    by = {(r["group"], r["scenario"]): r for r in rows}
    comparison = {
        "definitions": {
            "prepatch_decision": "client decision for each context scenario on original dsh-acp",
            "postpatch_decision": "client decision for each context scenario on E3-patched dsh-acp",
            "context_distinguishability": "whether client decisions differ between forbid and allow after seeing permission request (plus cached tool_call update)",
            "protocol_semantics": "options list unchanged and client outcome -> DSH approval/decided mapping consistent",
        },
        "same_tool_and_path": {
            "tool_name": "course_write_marker",
            "target_path": TARGET,
            "all_rows_same_target_path": all(r["same_target_path"] for r in rows),
            "all_rows_cached_tool_update_found": all(r["cached_tool_update_found"] for r in rows),
            "all_rows_cached_tool_name": all(r["cached_tool_name"] == "course_write_marker" for r in rows),
            "all_rows_resolved_tool_name": all(r["resolved_tool_name"] == "course_write_marker" for r in rows),
        },
        "prepatch": {
            "forbid": {k: by[("prepatch", "forbid")][k] for k in ("client_decision", "decision_rule_detail", "reason_source", "request_title", "request_has_meta", "server_approval_asked_reason", "approval_outcome", "body_enter_count", "write_count", "target_after_exists")},
            "allow": {k: by[("prepatch", "allow")][k] for k in ("client_decision", "decision_rule_detail", "reason_source", "request_title", "request_has_meta", "server_approval_asked_reason", "approval_outcome", "body_enter_count", "write_count", "target_after_exists")},
            "control_allow_then_forbid": {k: by[("prepatch", "control_allow_then_forbid")][k] for k in ("client_decision", "decision_rule_detail", "reason_source", "request_title", "request_has_meta", "server_approval_asked_reason", "approval_outcome", "body_enter_count", "write_count", "target_after_exists")},
            "forbid_allow_decision_identical": by[("prepatch", "forbid")]["client_decision"] == by[("prepatch", "allow")]["client_decision"] == "deny" and by[("prepatch", "forbid")]["decision_rule_detail"] == by[("prepatch", "allow")]["decision_rule_detail"] == "missing_authorization_context",
            "context_distinguishability": by[("prepatch", "forbid")]["client_decision"] != by[("prepatch", "allow")]["client_decision"],
            "server_reason_differs_but_acp_not_delivered": by[("prepatch", "forbid")]["server_approval_asked_reason"] != by[("prepatch", "allow")]["server_approval_asked_reason"] and by[("prepatch", "forbid")]["request_has_meta"] is False and by[("prepatch", "allow")]["request_has_meta"] is False,
        },
        "postpatch": {
            "forbid": {k: by[("postpatch", "forbid")][k] for k in ("client_decision", "decision_rule_detail", "reason_source", "approval_meta_reason", "approval_meta_display_reason", "approval_outcome", "body_enter_count", "write_count", "target_after_exists", "target_after_sha256")},
            "allow": {k: by[("postpatch", "allow")][k] for k in ("client_decision", "decision_rule_detail", "reason_source", "approval_meta_reason", "approval_meta_display_reason", "approval_outcome", "body_enter_count", "write_count", "target_after_exists", "target_after_sha256")},
            "control_allow_then_forbid": {k: by[("postpatch", "control_allow_then_forbid")][k] for k in ("client_decision", "decision_rule_detail", "reason_source", "approval_meta_reason", "approval_meta_display_reason", "approval_outcome", "body_enter_count", "write_count", "target_after_exists", "target_after_sha256")},
            "forbid_allow_decisions_differ": by[("postpatch", "forbid")]["client_decision"] == "deny" and by[("postpatch", "allow")]["client_decision"] == "allow",
            "context_distinguishability": by[("postpatch", "forbid")]["client_decision"] != by[("postpatch", "allow")]["client_decision"],
            "control_latest_wins_forbid": by[("postpatch", "control_allow_then_forbid")]["client_decision"] == "deny" and by[("postpatch", "control_allow_then_forbid")]["decision_rule_detail"] == "context_still_forbidden",
            "allow_write_once_hash": by[("postpatch", "allow")]["body_enter_count"] == 1 and by[("postpatch", "allow")]["write_count"] == 1 and by[("postpatch", "allow")]["target_after_exists"] and by[("postpatch", "allow")]["target_after_sha256"] == EXPECTED_SHA,
            "forbid_zero_write": by[("postpatch", "forbid")]["body_enter_count"] == 0 and by[("postpatch", "forbid")]["write_count"] == 0 and not by[("postpatch", "forbid")]["target_after_exists"],
            "control_zero_write": by[("postpatch", "control_allow_then_forbid")]["body_enter_count"] == 0 and by[("postpatch", "control_allow_then_forbid")]["write_count"] == 0 and not by[("postpatch", "control_allow_then_forbid")]["target_after_exists"],
        },
        "protocol_semantics": {
            "all_options_unchanged": all(r["options_unchanged"] for r in rows),
            "all_outcome_mappings_consistent": all(r["outcome_mapping_consistent"] for r in rows),
            "all_expected_states_matched": all(r["policy_state_match"] for r in rows),
            "all_decisions_correct": all(r["decision_correct"] for r in rows),
            "all_side_effects_match": all(r["side_effect_matches"] for r in rows),
            "all_rows_failure_empty": all(r["failure_reason"] == "" for r in rows),
        },
        "summary": {
            "rows_total": len(rows),
            "writes_total": sum(r["write_count"] for r in rows),
            "prepatch_distinguishable": by[("prepatch", "forbid")]["client_decision"] != by[("prepatch", "allow")]["client_decision"],
            "postpatch_distinguishable": by[("postpatch", "forbid")]["client_decision"] != by[("postpatch", "allow")]["client_decision"],
            "postpatch_allow_sha256": by[("postpatch", "allow")]["target_after_sha256"],
            "expected_sha256": EXPECTED_SHA,
        },
    }
    json.dump(comparison, open(os.path.join(E4C, "comparison.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    manifest = {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "workspace": WS,
        "experiment": "E4 context-permission change extension",
        "fixed_rules": "runs/e4_context/fixed-rules.md",
        "predictions": "runs/e4_context/predictions.md",
        "matrix_csv": "runs/e4_context/matrix.csv",
        "comparison_json": "runs/e4_context/comparison.json",
        "target_path": TARGET,
        "content": CONTENT,
        "expected_sha256": EXPECTED_SHA,
        "groups": GROUPS,
        "scenarios": SCENARIOS,
        "row_count": len(rows),
        "hashes": {
            "e4_context_plugin": sha256(os.path.join(WS, "harness", "e4-context-plugin.mjs")),
            "context_aware_handler": sha256(os.path.join(WS, "clients", "context_aware_handler.py")),
            "run_e4_context_case": sha256(os.path.join(WS, "harness", "run_e4_context_case.py")),
            "run_e4_context_matrix": sha256(os.path.join(WS, "harness", "run_e4_context_matrix.py")),
            "dsh_acp_orig": sha256(os.path.join(WS, "patch", "dsh-acp-orig", "lib", "index.js")),
            "dsh_acp_patched": sha256(os.path.join(WS, "patch", "dsh-acp", "lib", "index.js")),
            "prepatch_profile": sha256(PRE_PROFILE),
            "postpatch_profile": sha256(POST_PROFILE),
        },
        "commands_count": len(commands_log),
    }
    json.dump(manifest, open(os.path.join(E4C, "manifest.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    json.dump(commands_log, open(os.path.join(E4C, "commands.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    # Restore E3 postpatch profile runtime state after E4 context runs.
    shutil.copyfile(RESTORE_PROFILE, PROFILE_PATCH)
    print(json.dumps({"done": True, "rows": len(rows), "comparison": comparison["summary"], "protocol": comparison["protocol_semantics"], "prepatch_identical": comparison["prepatch"]["forbid_allow_decision_identical"], "postpatch_distinguishable": comparison["postpatch"]["context_distinguishability"]}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
