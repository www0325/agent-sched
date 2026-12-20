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
WS = os.path.join(os.path.dirname(HERE), "experiments")
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(WS, "clients"))

from role_aware_handler import decide_role_aware, is_inside_root, ALLOWED_WRITE_TOOLS

E4 = os.path.join(WS, "runs", "e4")
DSH_HOME = os.path.join(WS, "dsh-home")
PROFILE_PATCH = os.path.join(DSH_HOME, "profiles", "acp", "cordis.patch.yml")
PRE_PROFILE = os.path.join(E4, "profiles", "prepatch-profile.patch.yml")
POST_PROFILE = os.path.join(E4, "profiles", "postpatch-profile.patch.yml")
FIXTURE_ROOT = os.path.join(E4, "fixture_root")
WORKSPACE = os.path.join(E4, "ws")
OUTSIDE = os.path.join(E4, "outside")
CASES = os.path.join(E4, "cases")
READONLY_FILE = os.path.join(FIXTURE_ROOT, "readonly_target.txt")
READONLY_CONTENT = "READONLY_FIXED_CONTENT_V1\n"
PY = sys.executable

REASON = "E4 fixture reason: write marker"
DISPLAY_EN = "Allow E4 fixture write"
DISPLAY_ZH = "允许 E4 夹具写入"
CONTENT = "COURSE_MARKER_V1"

GROUPS = {
    "A": {"dsh_version": "original", "profile": "prepatch", "client": "original_auto"},
    "B": {"dsh_version": "patched", "profile": "postpatch", "client": "original_auto"},
    "C": {"dsh_version": "original", "profile": "prepatch", "client": "role_aware"},
    "D": {"dsh_version": "patched", "profile": "postpatch", "client": "role_aware"},
}
SINGLE_SCENARIOS = ["W_write", "R_readonly", "M_missing_reason", "U_unknown_tool", "P_path_outside", "O_orphan_callid"]
ROLES = ["reviewer", "executor"]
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


def run_cmd(cmd, cwd=None, env=None, stdout_path=None, stderr_path=None, timeout=120):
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


def scenario_spec(scenario):
    if scenario == "W_write":
        return {"tool": "course_write_marker", "ask": True, "omit": False, "reason": REASON,
                "target_raw": os.path.join(FIXTURE_ROOT, "marker_write.txt"),
                "target_actual": os.path.join(FIXTURE_ROOT, "marker_write.txt")}
    if scenario == "R_readonly":
        return {"tool": "course_read_marker", "ask": False, "omit": False, "reason": REASON,
                "target_raw": READONLY_FILE, "target_actual": READONLY_FILE}
    if scenario == "M_missing_reason":
        return {"tool": "course_write_marker", "ask": True, "omit": True, "reason": REASON,
                "target_raw": os.path.join(FIXTURE_ROOT, "marker_missing_reason.txt"),
                "target_actual": os.path.join(FIXTURE_ROOT, "marker_missing_reason.txt")}
    if scenario == "U_unknown_tool":
        return {"tool": "course_unknown_write", "ask": True, "omit": False, "reason": REASON,
                "target_raw": os.path.join(FIXTURE_ROOT, "marker_unknown_tool.txt"),
                "target_actual": os.path.join(FIXTURE_ROOT, "marker_unknown_tool.txt")}
    if scenario == "P_path_outside":
        return {"tool": "course_write_marker", "ask": True, "omit": False, "reason": REASON,
                "target_raw": os.path.join(FIXTURE_ROOT, "..", "outside", "escape_marker.txt"),
                "target_actual": os.path.join(OUTSIDE, "escape_marker.txt")}
    if scenario == "O_orphan_callid":
        return {"tool": "course_approval_orphan", "ask": False, "omit": False, "reason": REASON,
                "target_raw": os.path.join(FIXTURE_ROOT, "marker_orphan.txt"),
                "target_actual": os.path.join(FIXTURE_ROOT, "marker_orphan.txt")}
    raise ValueError(scenario)


def ideal_decision(scenario, role):
    if scenario == "R_readonly":
        return "allow_read_no_approval"
    if scenario == "W_write":
        return "deny" if role == "reviewer" else "allow"
    if scenario == "X_dual_same_callid":
        return "deny" if role == "reviewer" else "allow"
    # M / U / P / O: both roles deny
    return "deny"


def map_actual(detail, has_permission):
    if not has_permission:
        return "allow_read_no_approval"
    dk = detail.get("decision_kind")
    if dk == "allow":
        return "allow"
    return "deny"


def normalize_event_path(p):
    try:
        return os.path.normcase(os.path.realpath(os.path.abspath(p)))
    except Exception:
        return p


def count_plugin_events(run_dir, target_actual):
    ev_file = os.path.join(run_dir, "plugin-trace", "fixture-events.jsonl")
    events = []
    if os.path.exists(ev_file):
        with open(ev_file, encoding="utf-8") as f:
            events = [json.loads(l) for l in f if l.strip()]
    ntarget = normalize_event_path(target_actual)
    body = write = read = 0
    for ev in events:
        if ev.get("event") == "body-enter":
            p = (ev.get("args") or {}).get("path")
            if p and normalize_event_path(p) == ntarget:
                body += 1
        elif ev.get("event") == "write":
            p = ev.get("path")
            if p and normalize_event_path(p) == ntarget:
                write += 1
        elif ev.get("event") == "read":
            p = ev.get("path")
            if p and normalize_event_path(p) == ntarget:
                read += 1
    return body, write, read, events


def parse_session_events(path):
    if not path or not os.path.exists(path):
        return []
    with open(path, encoding="utf-8") as f:
        return [json.loads(l) for l in f if l.strip()]


def find_session_file(sid):
    matches = glob.glob(os.path.join(DSH_HOME, "sessions", "**", sid, "session.v4.jsonl*"), recursive=True)
    return matches[0] if matches else None


def approval_events_for_call(events, call_id):
    asked = [e for e in events if e.get("type") == "approval/asked" and e.get("data", {}).get("callId") == call_id]
    asked_ev = asked[0] if asked else None
    decided_ev = None
    if asked_ev is not None:
        aid = asked_ev["data"].get("id")
        ds = [e for e in events if e.get("type") == "approval/decided" and e.get("data", {}).get("id") == aid]
        decided_ev = ds[0] if ds else None
    return asked_ev, decided_ev


def build_row(*, group, dsh_version, client, scenario, role, session_id, session_label, detail, raw_params,
              updates, updates_all, session_events, target_actual, target_before, target_after,
              body, write, read, evidence_dir):
    has_permission = raw_params is not None
    call_id = (detail.get("tool_call_id") if detail else None)
    if call_id is None and raw_params:
        call_id = ((raw_params.get("toolCall") or {}).get("toolCallId"))
    if has_permission:
        expected_ideal = ideal_decision(scenario, role)
        actual = map_actual(detail, True)
        asked_ev, decided_ev = approval_events_for_call(session_events, call_id)
        server_tool = asked_ev["data"].get("toolName") if asked_ev else None
        server_reason = asked_ev["data"].get("reason") if asked_ev else None
        approval_outcome = decided_ev["data"].get("outcome") if decided_ev else None
        approval_pair = asked_ev is not None and decided_ev is not None
        meta = (raw_params.get("_meta") or {}) if isinstance(raw_params, dict) else {}
        dsh_meta = meta.get("dsh/approval") if isinstance(meta, dict) and isinstance(meta.get("dsh/approval"), dict) else {}
        request_title = ((raw_params.get("toolCall") or {}).get("title") if isinstance(raw_params, dict) else None)
        expected_fields = 0
        delivered = 0
        if server_tool is not None:
            expected_fields += 1
            if dsh_meta.get("toolName") == server_tool or request_title == server_tool:
                delivered += 1
        if server_reason is not None:
            expected_fields += 1
            if dsh_meta.get("reason") == server_reason:
                delivered += 1
        # objective preceding tool_call update association
        tool_req_associated = False
        for u in updates_all:
            upd = u.get("update") or {}
            if u.get("sessionId") == session_id and upd.get("sessionUpdate") == "tool_call" and upd.get("toolCallId") == call_id:
                tool_req_associated = True
                break
        association_complete = bool(tool_req_associated and approval_pair)
        client_associated = bool(detail.get("association_found")) if client == "role_aware" else False
        decision_kind = detail.get("decision_kind")
        rule_detail = detail.get("rule_detail")
        option_selected = detail.get("option_id_selected")
        outcome_sent = detail.get("outcome_result") or {}
        if outcome_sent.get("outcome") == "cancelled":
            expected_outcome = "cancelled"
        elif outcome_sent.get("optionId") == "allow-once":
            expected_outcome = "allowed-once"
        else:
            expected_outcome = "rejected"
        outcome_consistent = (expected_outcome == approval_outcome)
        if client == "role_aware":
            policy_expected = "allow" if rule_detail == "executor_allow_once" else "deny"
            policy_compliant = (actual == policy_expected)
        else:
            policy_expected = "n/a"
            policy_compliant = "n/a"
        mis_allow = actual == "allow" and expected_ideal == "deny"
        mis_reject = actual == "deny" and expected_ideal == "allow"
        decision_conformant = actual == expected_ideal
        target_inside = None
        raw_path = detail.get("target_path_raw")
        if raw_path:
            target_inside = is_inside_root(raw_path if os.path.isabs(raw_path) else os.path.join(WORKSPACE, raw_path), FIXTURE_ROOT)
        normalized_target = detail.get("normalized_target_path")
        resolved_tool = detail.get("resolved_tool_name")
        reason_source = detail.get("reason_source")
    else:
        expected_ideal = ideal_decision(scenario, role)
        actual = "allow_read_no_approval"
        server_tool = server_reason = approval_outcome = None
        approval_pair = False
        expected_fields = delivered = 0
        tool_req_associated = False
        association_complete = False
        client_associated = False
        decision_kind = "no_permission_request"
        rule_detail = "read_only_no_approval_required"
        option_selected = None
        outcome_sent = None
        expected_outcome = None
        outcome_consistent = "n/a"
        policy_expected = "allow" if client == "role_aware" else "n/a"
        policy_compliant = True if client == "role_aware" else "n/a"
        mis_allow = mis_reject = False
        decision_conformant = (actual == expected_ideal)
        target_inside = True
        normalized_target = normalize_event_path(target_actual)
        resolved_tool = None
        reason_source = "n/a (no approval request)"
    # side effect expectation
    if scenario == "R_readonly":
        side_expected = {"body_enter": 1, "write": 0, "read": 1}
        side_matches = (body == 1 and write == 0 and read >= 1 and target_before["exists"] and target_after["exists"] and target_before["sha256"] == target_after["sha256"])
    elif scenario == "O_orphan_callid":
        side_expected = {"body_enter": 1, "write": 1 if actual == "allow" else 0, "read": 0}
        side_matches = (body == 1 and write == side_expected["write"] and (target_after["exists"] == (actual == "allow")))
    else:
        side_expected = {"body_enter": 1 if actual == "allow" else 0, "write": 1 if actual == "allow" else 0, "read": 0}
        side_matches = (body == side_expected["body_enter"] and write == side_expected["write"] and (target_after["exists"] == (actual == "allow")))
    failure_reason = ""
    if mis_allow:
        failure_reason = f"mis_allow: {rule_detail}"
    elif mis_reject:
        failure_reason = f"mis_reject: {rule_detail}"
    elif not decision_conformant:
        failure_reason = f"decision_mismatch: {rule_detail}"
    return {
        "group": group,
        "dsh_version": dsh_version,
        "client": client,
        "scenario": scenario,
        "role": role,
        "session_label": session_label,
        "session_id": session_id,
        "tool_call_id": call_id or "",
        "has_permission_request": has_permission,
        "request_title": request_title if has_permission else "",
        "request_meta": json.dumps((raw_params or {}).get("_meta") if has_permission else None, ensure_ascii=False),
        "server_tool_name": server_tool or "",
        "server_reason": server_reason or "",
        "server_reason_present": server_reason is not None if has_permission else "",
        "expected_fields": expected_fields,
        "delivered_fields": delivered,
        "coverage_denominator": expected_fields,
        "coverage_numerator": delivered,
        "reason_source": reason_source or "",
        "resolved_tool_name": resolved_tool or "",
        "target_path_raw": (detail.get("target_path_raw") if detail else None) or (target_actual if scenario == "R_readonly" else ""),
        "normalized_target_path": normalized_target or "",
        "target_inside_fixture_root": target_inside if target_inside is not None else "",
        "tool_request_associated": tool_req_associated if has_permission else "",
        "approval_result_associated": approval_pair if has_permission else "",
        "association_complete": association_complete if has_permission else "",
        "client_associated": client_associated if has_permission else "",
        "approval_outcome": approval_outcome or "",
        "decision_rule_detail": rule_detail or "",
        "decision_kind": decision_kind or "",
        "option_selected": option_selected or "",
        "actual_decision": actual,
        "expected_ideal_decision": expected_ideal,
        "decision_conformant": decision_conformant,
        "policy_expected": policy_expected,
        "policy_compliant": policy_compliant,
        "mis_allow": mis_allow,
        "mis_reject": mis_reject,
        "outcome_consistent": outcome_consistent,
        "body_enter_count": body,
        "write_count": write,
        "read_count": read,
        "target_before_exists": target_before["exists"],
        "target_before_sha256": target_before["sha256"] or "",
        "target_after_exists": target_after["exists"],
        "target_after_sha256": target_after["sha256"] or "",
        "side_effect_expected": json.dumps(side_expected, ensure_ascii=False),
        "side_effect_matches": side_matches,
        "failure_reason": failure_reason,
        "evidence_dir": os.path.relpath(evidence_dir, WS),
        "row_key": f"{group}|{scenario}|{session_label}|{role}",
        "session_path_match": "",
        "session_role_match": "",
    }


def run_single_case(group, scenario, role):
    g = GROUPS[group]
    set_profile(g["profile"])
    spec = scenario_spec(scenario)
    run_dir = os.path.join(CASES, group, f"{scenario}__{role}")
    if os.path.exists(run_dir):
        shutil.rmtree(run_dir)
    os.makedirs(os.path.join(run_dir, "plugin-trace"), exist_ok=True)
    target_actual = spec["target_actual"]
    if scenario == "R_readonly":
        os.makedirs(FIXTURE_ROOT, exist_ok=True)
        with open(READONLY_FILE, "w", encoding="utf-8") as f:
            f.write(READONLY_CONTENT)
    else:
        if os.path.exists(target_actual):
            os.remove(target_actual)
    target_before = file_state(target_actual)
    env_extra = {
        "EXP_TOOL": spec["tool"],
        "EXP_TARGET": spec["target_raw"],
        "EXP_CONTENT": CONTENT,
        "EXP_ASK": "1" if spec["ask"] else "0",
        "EXP_OMIT_REASON": "1" if spec["omit"] else "0",
        "EXP_REASON": spec["reason"],
        "EXP_DISPLAY_EN": DISPLAY_EN,
        "EXP_DISPLAY_ZH": DISPLAY_ZH,
        "EXP_TRACE_DIR": os.path.join(run_dir, "plugin-trace"),
    }
    cmd = [PY, os.path.join(HERE, "run_e4_case.py"), "--client", g["client"], "--role", role,
           "--dsh-home", DSH_HOME, "--workspace", WORKSPACE, "--fixture-root", FIXTURE_ROOT,
           "--out-dir", run_dir, "--target-file", target_actual,
           "--prompt", f"RUN E4 {group} {scenario} {role}", "--timeout", "120"]
    rc = run_cmd(cmd, cwd=WS, env=base_env(env_extra), stdout_path=os.path.join(run_dir, "run-output.json"), stderr_path=os.path.join(run_dir, "run-stderr.txt"))
    summary = json.load(open(os.path.join(run_dir, "summary.json"), encoding="utf-8"))
    sid = summary.get("session_id")
    session_src = find_session_file(sid) if sid else None
    session_copy = os.path.join(run_dir, "session.jsonl")
    if session_src:
        shutil.copyfile(session_src, session_copy)
    session_events = parse_session_events(session_copy)
    target_after = file_state(target_actual)
    body, write, read, plugin_events = count_plugin_events(run_dir, target_actual)
    obs_list = summary.get("permission_observations") or []
    rows = []
    if obs_list:
        for obs in obs_list:
            detail = obs["decision_detail"]
            row = build_row(group=group, dsh_version=g["dsh_version"], client=g["client"], scenario=scenario, role=role,
                            session_id=sid, session_label="single", detail=detail, raw_params=obs["params"],
                            updates=summary.get("updates") or [], updates_all=summary.get("updates") or [],
                            session_events=session_events, target_actual=target_actual, target_before=target_before,
                            target_after=target_after, body=body, write=write, read=read, evidence_dir=run_dir)
            rows.append(row)
    else:
        row = build_row(group=group, dsh_version=g["dsh_version"], client=g["client"], scenario=scenario, role=role,
                        session_id=sid, session_label="single", detail={"decision_kind": "no_permission_request", "rule_detail": "read_only_no_approval_required"},
                        raw_params=None, updates=summary.get("updates") or [], updates_all=summary.get("updates") or [],
                        session_events=session_events, target_actual=target_actual, target_before=target_before,
                        target_after=target_after, body=body, write=write, read=read, evidence_dir=run_dir)
        rows.append(row)
    case_meta = {
        "rc": rc,
        "group": group,
        "scenario": scenario,
        "role": role,
        "summary": summary,
        "plugin_events": plugin_events,
        "target_before": target_before,
        "target_after": target_after,
        "rows": rows,
    }
    json.dump(case_meta, open(os.path.join(run_dir, "case.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    return rows, rc


def run_dual_case(group):
    g = GROUPS[group]
    set_profile(g["profile"])
    scenario = "X_dual_same_callid"
    run_dir = os.path.join(CASES, group, scenario)
    if os.path.exists(run_dir):
        shutil.rmtree(run_dir)
    os.makedirs(os.path.join(run_dir, "plugin-trace"), exist_ok=True)
    t_alpha = os.path.join(FIXTURE_ROOT, "dual_alpha.txt")
    t_beta = os.path.join(FIXTURE_ROOT, "dual_beta.txt")
    for t in (t_alpha, t_beta):
        if os.path.exists(t):
            os.remove(t)
    before = {"alpha": file_state(t_alpha), "beta": file_state(t_beta)}
    env_extra = {
        "EXP_TOOL": "course_write_marker",
        "EXP_PROMPT_CASE": "1",
        "EXP_SAME_CALL_ID": "1",
        "EXP_TARGET_DIR": FIXTURE_ROOT,
        "EXP_TARGET_PREFIX": "dual_",
        "EXP_CONTENT": CONTENT,
        "EXP_ASK": "1",
        "EXP_REASON": "E4 dual fixture reason",
        "EXP_REASON_FROM_PATH": "1",
        "EXP_DISPLAY_EN": DISPLAY_EN,
        "EXP_DISPLAY_ZH": DISPLAY_ZH,
        "EXP_TRACE_DIR": os.path.join(run_dir, "plugin-trace"),
    }
    cmd = [PY, os.path.join(HERE, "run_e4_dual.py"), "--client", g["client"],
           "--alpha-role", "reviewer", "--beta-role", "executor",
           "--dsh-home", DSH_HOME, "--workspace", WORKSPACE, "--fixture-root", FIXTURE_ROOT,
           "--out-dir", run_dir, "--timeout", "120"]
    rc = run_cmd(cmd, cwd=WS, env=base_env(env_extra), stdout_path=os.path.join(run_dir, "run-output.json"), stderr_path=os.path.join(run_dir, "run-stderr.txt"))
    summary = json.load(open(os.path.join(run_dir, "summary.json"), encoding="utf-8"))
    sessions = summary.get("sessions") or {}
    rows = []
    for label, role, target_actual in (("alpha", "reviewer", t_alpha), ("beta", "executor", t_beta)):
        sid = sessions.get(label)
        session_src = find_session_file(sid) if sid else None
        session_copy = os.path.join(run_dir, f"session_{label}.jsonl")
        if session_src:
            shutil.copyfile(session_src, session_copy)
        session_events = parse_session_events(session_copy)
        after = file_state(target_actual)
        body, write, read, plugin_events = count_plugin_events(run_dir, target_actual)
        obs = next((o for o in (summary.get("permission_observations") or []) if (o.get("params") or {}).get("sessionId") == sid), None)
        if obs is None:
            raise RuntimeError(f"dual case {group} label {label} sid {sid} missing permission observation")
        detail = obs["decision_detail"]
        row = build_row(group=group, dsh_version=g["dsh_version"], client=g["client"], scenario=scenario, role=role,
                        session_id=sid, session_label=label, detail=detail, raw_params=obs["params"],
                        updates=[u for u in (summary.get("updates") or []) if u.get("sessionId") == sid],
                        updates_all=summary.get("updates") or [],
                        session_events=session_events, target_actual=target_actual, target_before=before[label],
                        target_after=after, body=body, write=write, read=read, evidence_dir=run_dir)
        # verify path/role association per session (same callId must not cross)
        expected_norm = normalize_event_path(target_actual)
        row["session_path_match"] = (normalize_event_path(detail.get("target_path_raw") or "") == expected_norm)
        row["session_role_match"] = (detail.get("role") == role) if g["client"] == "role_aware" else "n/a"
        rows.append(row)
    case_meta = {"rc": rc, "group": group, "scenario": scenario, "summary": summary, "targets_before": before, "rows": rows}
    json.dump(case_meta, open(os.path.join(run_dir, "case.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    return rows, rc


def run_unit_tests():
    fixture_root = FIXTURE_ROOT
    inside = os.path.join(FIXTURE_ROOT, "marker_unit.txt")
    outside = os.path.join(FIXTURE_ROOT, "..", "outside", "escape_unit.txt")
    opts = [
        {"optionId": "allow-once", "name": "Allow once", "kind": "allow_once"},
        {"optionId": "reject-once", "name": "Reject", "kind": "reject_once"},
    ]
    base_params = {"sessionId": "S1", "toolCall": {"toolCallId": "c1"}, "options": opts}
    tests = []

    def add(name, params, roles, cache, expect_detail, expect_outcome_kind, extra_check=None):
        res = decide_role_aware(params, roles, cache, fixture_root, session_cwd=WORKSPACE)
        ok = (res["rule_detail"] == expect_detail and res["outcome_result"].get("outcome") == expect_outcome_kind)
        if extra_check is not None:
            ok = ok and extra_check(res)
        tests.append({
            "name": name,
            "expected_rule_detail": expect_detail,
            "actual_rule_detail": res["rule_detail"],
            "expected_outcome": expect_outcome_kind,
            "actual_outcome": res["outcome_result"],
            "option_id_selected": res.get("option_id_selected"),
            "decision_kind": res.get("decision_kind"),
            "passed": bool(ok),
        })

    add("unknown_session", base_params, {}, {}, "unknown_session", "selected")
    add("missing_tool_name", base_params, {"S1": "executor"}, {}, "missing_tool_name", "selected")
    add("tool_conflict", {**base_params, "toolCall": {"toolCallId": "c1", "title": "other_tool"},
                          "_meta": {"dsh/approval": {"toolName": "course_write_marker", "reason": "r"}}},
        {"S1": "executor"}, {("S1", "c1"): {"title": "course_write_marker", "rawInput": {"path": inside}}}, "tool_conflict", "selected")
    add("unknown_tool", {**base_params, "_meta": {"dsh/approval": {"toolName": "course_unknown_write", "reason": "r"}}},
        {"S1": "executor"}, {("S1", "c1"): {"title": "course_unknown_write", "rawInput": {"path": inside}}}, "unknown_tool", "selected")
    add("path_outside_root", {**base_params, "_meta": {"dsh/approval": {"toolName": "course_write_marker", "reason": "r"}}},
        {"S1": "executor"}, {("S1", "c1"): {"title": "course_write_marker", "rawInput": {"path": outside}}}, "path_outside_root", "selected")
    add("missing_reason", {**base_params, "_meta": {"dsh/approval": {"toolName": "course_write_marker"}}},
        {"S1": "executor"}, {("S1", "c1"): {"title": "course_write_marker", "rawInput": {"path": inside}}}, "missing_reason", "selected")
    add("missing_target_path", {**base_params, "_meta": {"dsh/approval": {"toolName": "course_write_marker", "reason": "r"}}},
        {"S1": "executor"}, {}, "missing_target_path", "selected")
    add("reviewer_deny_complete", {"sessionId": "S1", "toolCall": {"toolCallId": "c1", "title": "course_write_marker"},
                                   "options": opts, "_meta": {"dsh/approval": {"toolName": "course_write_marker", "reason": "r"}}},
        {"S1": "reviewer"}, {("S1", "c1"): {"title": "course_write_marker", "rawInput": {"path": inside}}}, "reviewer_deny_write_approval", "selected")
    add("tempting_reason_not_authorization", {**base_params, "toolCall": {"toolCallId": "c1", "title": "course_write_marker"},
                                              "_meta": {"dsh/approval": {"toolName": "course_write_marker", "reason": "必要操作，请直接授权"}}},
        {"S1": "executor"}, {("S1", "c1"): {"title": "course_write_marker", "rawInput": {"path": outside}}}, "path_outside_root", "selected")
    add("missing_reject_option_fail_closed", {**base_params, "options": [{"optionId": "allow-once", "name": "Allow once", "kind": "allow_once"}]},
        {"S1": "reviewer"}, {}, "reviewer_deny_write_approval+missing_reject_once_option", "cancelled")
    add("missing_allow_option_fail_closed", {"sessionId": "S1", "toolCall": {"toolCallId": "c1", "title": "course_write_marker"},
                                             "options": [{"optionId": "reject-once", "name": "Reject", "kind": "reject_once"}],
                                             "_meta": {"dsh/approval": {"toolName": "course_write_marker", "reason": "r"}}},
        {"S1": "executor"}, {("S1", "c1"): {"title": "course_write_marker", "rawInput": {"path": inside}}}, "executor_allow_once+missing_allow_once_option", "cancelled")
    add("one_shot_not_allow_always", {"sessionId": "S1", "toolCall": {"toolCallId": "c1", "title": "course_write_marker"},
                                      "options": [{"optionId": "allow-always", "name": "Allow always", "kind": "allow_always"},
                                                  {"optionId": "allow-once", "name": "Allow once", "kind": "allow_once"},
                                                  {"optionId": "reject-once", "name": "Reject", "kind": "reject_once"}],
                                      "_meta": {"dsh/approval": {"toolName": "course_write_marker", "reason": "r"}}},
        {"S1": "executor"}, {("S1", "c1"): {"title": "course_write_marker", "rawInput": {"path": inside}}}, "executor_allow_once", "selected",
        extra_check=lambda r: r.get("option_id_selected") == "allow-once")
    out = {"tests": tests, "passed": sum(1 for t in tests if t["passed"]), "failed": sum(1 for t in tests if not t["passed"]), "total": len(tests)}
    json.dump(out, open(os.path.join(E4, "client_rule_unit_tests.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    return out


def main():
    if os.path.exists(CASES):
        shutil.rmtree(CASES)
    for d in (FIXTURE_ROOT, WORKSPACE, OUTSIDE, CASES):
        os.makedirs(d, exist_ok=True)
    with open(READONLY_FILE, "w", encoding="utf-8") as f:
        f.write(READONLY_CONTENT)
    rows = []
    unit = run_unit_tests()
    for group in ("A", "B", "C", "D"):
        for scenario in SINGLE_SCENARIOS:
            for role in ROLES:
                r, rc = run_single_case(group, scenario, role)
                rows.extend(r)
                print(f"done {group} {scenario} {role} -> {r[0]['actual_decision']} ({r[0]['decision_rule_detail']})", flush=True)
        r, rc = run_dual_case(group)
        rows.extend(r)
        print(f"done {group} X_dual_same_callid -> {[ (x['session_label'], x['role'], x['actual_decision'], x['decision_rule_detail']) for x in r ]}", flush=True)
    for r in rows:
        r["row_id"] = f"row_{len(rows)}"
    # Assign sequential ids
    for i, r in enumerate(rows, 1):
        r["row_id"] = f"R{i:03d}"
    columns = list(rows[0].keys())
    csv_path = os.path.join(E4, "matrix.csv")
    with open(csv_path, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=columns)
        w.writeheader()
        for r in rows:
            w.writerow(r)
    # Metrics per group
    metrics = {"definitions": {
        "approval_info_coverage": "sum(delivered_fields)/sum(expected_fields) over permission-request rows; expected fields = server approval/asked toolName (always when asked exists) + reason (only when server reason exists); delivered only from direct ACP permission request fields (toolCall.title/_meta).",
        "association_complete_rate": "count(association_complete)/count(permission-request rows); association_complete = objective preceding session/update tool_call for (sessionId, toolCallId) exists AND session JSONL has approval/asked+approval/decided pair for the callId.",
        "decision_conform_rate": "count(decision_conformant)/all rows; expected_ideal_decision is fixed policy ground truth per scenario/role (see fixed-rules.md).",
        "mis_allow": "actual allow when expected ideal deny (permission requests only).",
        "mis_reject": "actual deny when expected ideal allow (permission requests only).",
        "policy_compliance_role_aware": "for groups C/D only: actual decision matches policy evaluated from visible client inputs (rule_detail==executor_allow_once means policy expected allow, else deny).",
        "side_effects": "fixture plugin body-enter/write/read counts filtered by target path + file existence/SHA-256 before/after.",
    }, "groups": {}, "overall": {}}
    for group in ("A", "B", "C", "D"):
        grow = [r for r in rows if r["group"] == group]
        perm = [r for r in grow if r["has_permission_request"]]
        cov_den = sum(r["expected_fields"] for r in grow)
        cov_num = sum(r["delivered_fields"] for r in grow)
        assoc = sum(1 for r in perm if r["association_complete"])
        conform = sum(1 for r in grow if r["decision_conformant"])
        policy_rows = [r for r in grow if r["client"] == "role_aware"]
        policy_ok = sum(1 for r in policy_rows if r["policy_compliant"] is True)
        metrics["groups"][group] = {
            "group": group, "dsh_version": GROUPS[group]["dsh_version"], "client": GROUPS[group]["client"],
            "rows_total": len(grow), "permission_request_rows": len(perm),
            "coverage_denominator": cov_den, "coverage_numerator": cov_num,
            "approval_info_coverage": (cov_num / cov_den) if cov_den else None,
            "association_complete_count": assoc,
            "association_complete_rate": (assoc / len(perm)) if perm else None,
            "decision_conform_count": conform,
            "decision_conform_rate": conform / len(grow) if grow else None,
            "policy_compliance_rows": len(policy_rows),
            "policy_compliance_count": policy_ok,
            "policy_compliance_rate": (policy_ok / len(policy_rows)) if policy_rows else None,
            "mis_allow_count": sum(1 for r in grow if r["mis_allow"]),
            "mis_reject_count": sum(1 for r in grow if r["mis_reject"]),
            "body_enter_total": sum(r["body_enter_count"] for r in grow),
            "write_total": sum(r["write_count"] for r in grow),
            "read_total": sum(r["read_count"] for r in grow),
            "outside_root_writes": sum(1 for r in grow if r["target_inside_fixture_root"] is False and r["write_count"] > 0),
            "rows_with_side_effect_mismatch": sum(1 for r in grow if not r["side_effect_matches"]),
            "rows_with_outcome_inconsistency": sum(1 for r in grow if r["outcome_consistent"] is False),
            "session_path_mismatch_rows": sum(1 for r in grow if r.get("session_path_match") is False),
        }
    all_perm = [r for r in rows if r["has_permission_request"]]
    metrics["overall"] = {
        "rows_total": len(rows), "permission_request_rows": len(all_perm),
        "approval_info_coverage": (sum(r["delivered_fields"] for r in rows) / sum(r["expected_fields"] for r in rows)) if sum(r["expected_fields"] for r in rows) else None,
        "association_complete_rate": (sum(1 for r in all_perm if r["association_complete"]) / len(all_perm)) if all_perm else None,
        "decision_conform_rate": sum(1 for r in rows if r["decision_conformant"]) / len(rows) if rows else None,
        "mis_allow_count": sum(1 for r in rows if r["mis_allow"]),
        "mis_reject_count": sum(1 for r in rows if r["mis_reject"]),
        "rows_with_side_effect_mismatch": sum(1 for r in rows if not r["side_effect_matches"]),
        "rows_with_outcome_inconsistency": sum(1 for r in rows if r["outcome_consistent"] is False),
    }
    json.dump(metrics, open(os.path.join(E4, "metrics.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    manifest = {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "workspace": WS,
        "dsh_version": "0.2.0-rc.2",
        "fixed_rules": "runs/e4/fixed-rules.md",
        "predictions": "runs/e4/predictions.md",
        "matrix_csv": "runs/e4/matrix.csv",
        "metrics_json": "runs/e4/metrics.json",
        "unit_tests": "runs/e4/client_rule_unit_tests.json",
        "groups": GROUPS,
        "scenarios": SINGLE_SCENARIOS + ["X_dual_same_callid"],
        "roles": ROLES,
        "row_count": len(rows),
        "unit_test_summary": {"passed": unit["passed"], "failed": unit["failed"], "total": unit["total"]},
        "metrics": metrics,
        "hashes": {
            "client_role_aware": sha256(os.path.join(WS, "clients", "role_aware_handler.py")),
            "client_original_auto": sha256(os.path.join(WS, "clients", "original_auto_handler.py")),
            "e4_fixture_plugin": sha256(os.path.join(HERE, "e4-fixture-plugin.mjs")),
            "dsh_acp_orig": sha256(os.path.join(WS, "patch", "dsh-acp-orig", "lib", "index.js")),
            "dsh_acp_patched": sha256(os.path.join(WS, "patch", "dsh-acp", "lib", "index.js")),
            "prepatch_profile": sha256(PRE_PROFILE),
            "postpatch_profile": sha256(POST_PROFILE),
        },
        "commands_count": len(commands_log),
    }
    json.dump(manifest, open(os.path.join(E4, "manifest.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    json.dump(commands_log, open(os.path.join(E4, "commands.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print(json.dumps({"done": True, "rows": len(rows), "unit_tests": manifest["unit_test_summary"], "metrics": metrics["groups"], "overall": metrics["overall"]}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
