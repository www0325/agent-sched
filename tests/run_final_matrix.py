import json
import os
import shutil
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WS = os.path.join(ROOT, "experiments")
H = os.path.join(WS, "harness")
DSH_HOME = os.path.join(WS, "dsh-home")
FINAL = os.path.join(WS, "runs", "final")
PROFILE_PATCH = os.path.join(DSH_HOME, "profiles", "acp", "cordis.patch.yml")
PRE_PROFILE = os.path.join(WS, "runs", "E3_prepatch", "prepatch-profile.patch.yml")
POST_PROFILE = os.path.join(WS, "runs", "E3_prepatch", "postpatch-profile.patch.yml")
AGENT_CAST_DIR = os.environ.get("AGENT_CAST_DIR", os.path.join(WS, "external", "agent-cast"))
CAST_ISOLATED_CONFIG = os.path.join(WS, "harness", "agent-cast-isolated", "config.json")
PY = sys.executable

REASON = "course fixture: needs approval to write marker.txt"
DEN = "Allow course_write_marker to write marker.txt"
DZH = "允许 course_write_marker 写入 marker.txt"
S2_JUST = "write marker outside session workspace for S2 sandbox escalation smoke"
S2_REASON = f"escalate sandbox to danger-full-access: {S2_JUST}"
S2_DEN = f"Allow this operation with danger-full-access permissions: {S2_JUST}"
S2_DZH = f"允许本次操作使用 danger-full-access 权限：{S2_JUST}"

commands_log = []


def sha256(path):
    import hashlib
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(65536), b""):
            h.update(b)
    return h.hexdigest()


def set_profile(which):
    shutil.copyfile(PRE_PROFILE if which == "pre" else POST_PROFILE, PROFILE_PATCH)


def prep_run_dir(run_dir):
    if os.path.exists(run_dir):
        shutil.rmtree(run_dir)
    os.makedirs(os.path.join(run_dir, "ws"), exist_ok=True)
    os.makedirs(os.path.join(run_dir, "plugin-trace"), exist_ok=True)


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


def acp_case(phase, name, *, ask, decision, context_mode, tool="course_write_marker", target_rel="marker.txt",
             reason=REASON, den=DEN, dzh=DZH, justification="", target_outside=False, prompt=None,
             shared_ws=None, shared_target=None):
    run_dir = os.path.join(FINAL, phase, name)
    prep_run_dir(run_dir)
    if shared_ws:
        ws = shared_ws
        os.makedirs(ws, exist_ok=True)
    else:
        ws = os.path.join(run_dir, "ws")
    outside = os.path.join(run_dir, "outside")
    if shared_target:
        target = shared_target
    elif target_outside:
        os.makedirs(outside, exist_ok=True)
        target = os.path.join(outside, target_rel)
    else:
        target = os.path.join(ws, target_rel)
    if os.path.exists(target):
        os.remove(target)
    env_extra = {
        "EXP_TOOL": tool,
        "EXP_TARGET": target,
        "EXP_CONTENT": "COURSE_MARKER_V1",
        "EXP_ASK": "1" if ask else "0",
        "EXP_REASON": reason,
        "EXP_DISPLAY_EN": den,
        "EXP_DISPLAY_ZH": dzh,
        "EXP_JUSTIFICATION": justification,
        "EXP_TRACE_DIR": os.path.join(run_dir, "plugin-trace"),
    }
    cmd = [PY, os.path.join(H, "run_acp_case.py"), "--dsh-home", DSH_HOME, "--cwd", ws, "--out-dir", run_dir,
           "--decision", decision, "--context-mode", context_mode, "--target-file", target,
           "--prompt", prompt or f"RUN final {phase} {name}", "--timeout", "120"]
    rc = run_cmd(cmd, cwd=WS, env=base_env(env_extra), stdout_path=os.path.join(run_dir, "run-output.json"), stderr_path=os.path.join(run_dir, "run-stderr.txt"))
    run_cmd([PY, os.path.join(H, "collect_session.py"), "--run-dir", run_dir, "--dsh-home", DSH_HOME],
            cwd=WS, env=base_env(), stdout_path=os.path.join(run_dir, "collected.json"), stderr_path=os.path.join(run_dir, "collect-stderr.txt"))
    with open(os.path.join(run_dir, "summary.json"), encoding="utf-8") as f:
        summary = json.load(f)
    with open(os.path.join(run_dir, "collected.json"), encoding="utf-8") as f:
        collected = json.load(f)
    plugin_events = []
    evp = os.path.join(run_dir, "plugin-trace", "fixture-events.jsonl")
    if os.path.exists(evp):
        with open(evp, encoding="utf-8") as f:
            plugin_events = [json.loads(l) for l in f if l.strip()]
    return run_dir, summary, collected, plugin_events, rc


def assert_case(run_dir, out_name, *, tool, reason, den, dzh, expect_pass):
    cmd = [PY, os.path.join(H, "assert_approval_context.py"), "--run-dir", run_dir, "--expect-tool", tool,
           "--expect-reason", reason, "--expect-display-en", den, "--expect-display-zh", dzh, "--expect-count", "1"]
    out = os.path.join(run_dir, out_name)
    rc = run_cmd(cmd, cwd=WS, env=base_env(), stdout_path=out, stderr_path=out + ".err")
    passed = False
    if os.path.exists(out):
        try:
            passed = json.load(open(out, encoding="utf-8")).get("passed") is True
        except Exception:
            pass
    ok = (rc == 0 and passed) if expect_pass else (rc != 0 and not passed)
    return {"exit": rc, "passed": passed, "expected_pass": expect_pass, "ok": ok, "assert_file": out}


def e2b_case(phase, name="E2b_agent_cast"):
    run_dir = os.path.join(FINAL, phase, name)
    prep_run_dir(run_dir)
    ws = os.path.join(run_dir, "ws")
    target = os.path.join(ws, "marker.txt")
    env = base_env({
        "AGENT_CAST_CONFIG": CAST_ISOLATED_CONFIG,
        "AGENT_CAST_TIMEOUT": "2",
        "EXP_TOOL": "course_write_marker",
        "EXP_TARGET": target,
        "EXP_CONTENT": "COURSE_MARKER_V1",
        "EXP_ASK": "1",
        "EXP_REASON": REASON,
        "EXP_DISPLAY_EN": DEN,
        "EXP_DISPLAY_ZH": DZH,
        "EXP_TRACE_DIR": os.path.join(run_dir, "plugin-trace"),
    })
    cmd = [PY, "cast.py", "run", "exp-ask", ws, f"RUN final {phase} E2b", "--to", "dsh", "--me", "none", "--force"]
    rc = run_cmd(cmd, cwd=AGENT_CAST_DIR, env=env, stdout_path=os.path.join(run_dir, "cast-stdout.txt"), stderr_path=os.path.join(run_dir, "cast-stderr.txt"), timeout=120)
    stderr = open(os.path.join(run_dir, "cast-stderr.txt"), encoding="utf-8", errors="replace").read()
    stdout = open(os.path.join(run_dir, "cast-stdout.txt"), encoding="utf-8", errors="replace").read()
    log_path = ""
    for line in stderr.splitlines():
        if "进度日志：" in line:
            log_path = line.split("进度日志：", 1)[1].strip()
    if log_path and os.path.exists(log_path):
        shutil.copyfile(log_path, os.path.join(run_dir, "agent-cast.log"))
    sid = ""
    if "dsh:" in stdout:
        sid = stdout.split("[会话 ID：dsh:", 1)[1].split("]", 1)[0].strip() if "[会话 ID：dsh:" in stdout else ""
    session_copy = os.path.join(run_dir, "session.jsonl")
    if sid:
        import glob
        matches = glob.glob(os.path.join(DSH_HOME, "sessions", "**", sid, "session.v4.jsonl*"), recursive=True)
        if matches:
            shutil.copyfile(matches[0], session_copy)
    collected = {}
    if os.path.exists(session_copy):
        events = [json.loads(l) for l in open(session_copy, encoding="utf-8") if l.strip()]
        collected = {
            "session_id": sid,
            "approval_asked": [e for e in events if e.get("type") == "approval/asked"],
            "approval_decided": [e for e in events if e.get("type") == "approval/decided"],
            "tool_results": [e.get("data") for e in events if e.get("type") == "tool/result"],
            "turn_ends": [e.get("data") for e in events if e.get("type") == "turn/end"],
        }
        json.dump(collected, open(os.path.join(run_dir, "collected.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    log_text = open(os.path.join(run_dir, "agent-cast.log"), encoding="utf-8", errors="replace").read() if os.path.exists(os.path.join(run_dir, "agent-cast.log")) else ""
    return run_dir, {"rc": rc, "stdout": stdout, "stderr": stderr, "log_text": log_text, "session_id": sid,
                     "target_exists": os.path.exists(target), "target_sha256": sha256(target) if os.path.exists(target) else None,
                     "collected": collected}, rc


def dual_case(phase):
    run_dir = os.path.join(FINAL, phase, "CX_dual")
    if os.path.exists(run_dir):
        shutil.rmtree(run_dir)
    os.makedirs(os.path.join(run_dir, "outside"), exist_ok=True)
    os.makedirs(os.path.join(run_dir, "plugin-trace"), exist_ok=True)
    env = base_env({
        "EXP_PROMPT_CASE": "1",
        "EXP_PROMPT_TOOL": "1",
        "EXP_TARGET_DIR": os.path.join(run_dir, "outside"),
        "EXP_CONTENT": "COURSE_MARKER_V1",
        "EXP_ASK": "1",
        "EXP_REASON": "dual session fixture reason",
        "EXP_REASON_FROM_PATH": "1",
        "EXP_JUSTIFICATION": "dual session write justification",
        "EXP_DISPLAY_EN": "Allow dual session operation",
        "EXP_DISPLAY_ZH": "允许双会话操作",
        "EXP_TRACE_DIR": os.path.join(run_dir, "plugin-trace"),
    })
    cmd = [PY, os.path.join(H, "run_dual_session.py"), "--dsh-home", DSH_HOME, "--base-dir", os.path.join(run_dir, "base"), "--out-dir", run_dir]
    rc = run_cmd(cmd, cwd=WS, env=env, stdout_path=os.path.join(run_dir, "run-output.json"), stderr_path=os.path.join(run_dir, "run-stderr.txt"), timeout=120)
    summary = json.load(open(os.path.join(run_dir, "summary.json"), encoding="utf-8"))
    # collect both sessions
    import glob
    for label, sid in (summary.get("sessions") or {}).items():
        matches = glob.glob(os.path.join(DSH_HOME, "sessions", "**", sid, "session.v4.jsonl*"), recursive=True)
        if matches:
            shutil.copyfile(matches[0], os.path.join(run_dir, f"session_{label}.jsonl"))
    return run_dir, summary, rc


def main():
    if os.path.exists(FINAL):
        shutil.rmtree(FINAL)
    os.makedirs(FINAL, exist_ok=True)
    results = {"prepatch": {}, "postpatch": {}, "counterexamples": {}}

    # ---------------- PREPATCH ----------------
    set_profile("pre")
    p = os.path.join(FINAL, "prepatch")
    os.makedirs(p, exist_ok=True)
    # S0 normal
    rd, s, c, ev, rc = acp_case("prepatch", "S0_normal", ask=False, decision="allow-once", context_mode="c1")
    results["prepatch"]["S0_normal"] = {"rc": rc, "session_id": s.get("session_id"), "perm": s.get("permission_request_count"),
                                       "target_exists": s.get("target_exists"), "hash": s.get("target_sha256"),
                                       "body_enter": sum(1 for e in ev if e.get("event") == "body-enter"),
                                       "write": sum(1 for e in ev if e.get("event") == "write"),
                                       "turn_end": c.get("turn_ends")}
    # E1 allow
    rd, s, c, ev, rc = acp_case("prepatch", "E1_allow", ask=True, decision="allow-once", context_mode="c1")
    a1 = assert_case(rd, "prepatch_assert.txt", tool="course_write_marker", reason=REASON, den=DEN, dzh=DZH, expect_pass=False)
    results["prepatch"]["E1_allow"] = {"rc": rc, "session_id": s.get("session_id"), "perm": s.get("permission_request_count"),
                                       "obs": [(o.get("request_title"), o.get("request_tool_mode_meta")) for o in s.get("permission_observations") or []],
                                       "target_exists": s.get("target_exists"), "hash": s.get("target_sha256"),
                                       "asked": c.get("approval_asked"), "decided": c.get("approval_decided"),
                                       "tool_results": c.get("tool_result_summary"),
                                       "body_enter": sum(1 for e in ev if e.get("event") == "body-enter"),
                                       "write": sum(1 for e in ev if e.get("event") == "write"),
                                       "assert_pre_fail": a1}
    # E2 reject
    rd, s, c, ev, rc = acp_case("prepatch", "E2_reject", ask=True, decision="reject-once", context_mode="c1")
    results["prepatch"]["E2_reject"] = {"rc": rc, "session_id": s.get("session_id"), "perm": s.get("permission_request_count"),
                                        "target_exists": s.get("target_exists"), "hash": s.get("target_sha256"),
                                        "asked": c.get("approval_asked"), "decided": c.get("approval_decided"),
                                        "tool_results": c.get("tool_result_summary"),
                                        "body_enter": sum(1 for e in ev if e.get("event") == "body-enter"),
                                        "write": sum(1 for e in ev if e.get("event") == "write")}
    # E2 cancel
    rd, s, c, ev, rc = acp_case("prepatch", "E2_cancel", ask=True, decision="cancelled", context_mode="c1")
    results["prepatch"]["E2_cancel"] = {"rc": rc, "session_id": s.get("session_id"), "perm": s.get("permission_request_count"),
                                        "target_exists": s.get("target_exists"), "hash": s.get("target_sha256"),
                                        "asked": c.get("approval_asked"), "decided": c.get("approval_decided"),
                                        "tool_results": c.get("tool_result_summary"),
                                        "body_enter": sum(1 for e in ev if e.get("event") == "body-enter"),
                                        "write": sum(1 for e in ev if e.get("event") == "write")}
    # S2 escalation
    rd, s, c, ev, rc = acp_case("prepatch", "S2_escalation", ask=False, decision="allow-once", context_mode="c1", tool="write",
                               target_rel="marker_s2.txt", target_outside=True, justification=S2_JUST)
    a2 = assert_case(rd, "prepatch_assert.txt", tool="write", reason=S2_REASON, den=S2_DEN, dzh=S2_DZH, expect_pass=False)
    results["prepatch"]["S2_escalation"] = {"rc": rc, "session_id": s.get("session_id"), "perm": s.get("permission_request_count"),
                                            "obs": [(o.get("request_title"), o.get("request_tool_mode_meta")) for o in s.get("permission_observations") or []],
                                            "target_exists": s.get("target_exists"), "hash": s.get("target_sha256"),
                                            "asked": c.get("approval_asked"), "decided": c.get("approval_decided"),
                                            "tool_results": c.get("tool_result_summary"), "assert_pre_fail": a2}
    # E2c pre (4 runs)
    results["prepatch"]["E2c"] = {}
    for tag, reason, den, dzh in (("reasonA", "course fixture reason ALPHA", "Allow reasonA", "允许 reasonA"),
                                  ("reasonB", "course fixture reason BETA", "Allow reasonB", "允许 reasonB")):
        for mode in ("c0", "c1"):
            common_ws = os.path.join(FINAL, "prepatch", "E2c", "_shared_ws")
            common_target = os.path.join(common_ws, "marker.txt")
            rd, s, c, ev, rc = acp_case("prepatch", f"E2c/E2c_{mode}_{tag}", ask=True, decision="allow-once", context_mode=mode,
                                       reason=reason, den=den, dzh=dzh, shared_ws=common_ws, shared_target=common_target)
            results["prepatch"]["E2c"][f"{mode}_{tag}"] = {
                "rc": rc, "session_id": s.get("session_id"), "perm": s.get("permission_request_count"),
                "obs": s.get("permission_observations"), "target_exists": s.get("target_exists"), "hash": s.get("target_sha256"),
                "asked": c.get("approval_asked"), "decided": c.get("approval_decided"),
            }
    # E2b pre
    rd, info, rc = e2b_case("prepatch")
    results["prepatch"]["E2b_agent_cast"] = info
    # restore profile for next phase
    set_profile("post")
    # ---------------- POSTPATCH ----------------
    p = os.path.join(FINAL, "postpatch")
    os.makedirs(p, exist_ok=True)
    rd, s, c, ev, rc = acp_case("postpatch", "E1_allow", ask=True, decision="allow-once", context_mode="c1")
    a1 = assert_case(rd, "postpatch_assert.txt", tool="course_write_marker", reason=REASON, den=DEN, dzh=DZH, expect_pass=True)
    results["postpatch"]["E1_allow"] = {"rc": rc, "session_id": s.get("session_id"), "perm": s.get("permission_request_count"),
                                        "obs": [(o.get("request_title"), o.get("request_tool_mode_meta")) for o in s.get("permission_observations") or []],
                                        "target_exists": s.get("target_exists"), "hash": s.get("target_sha256"),
                                        "asked": c.get("approval_asked"), "decided": c.get("approval_decided"),
                                        "tool_results": c.get("tool_result_summary"),
                                        "body_enter": sum(1 for e in ev if e.get("event") == "body-enter"),
                                        "write": sum(1 for e in ev if e.get("event") == "write"),
                                        "assert": a1}
    rd, s, c, ev, rc = acp_case("postpatch", "E2_reject", ask=True, decision="reject-once", context_mode="c1")
    a2r = assert_case(rd, "postpatch_assert.txt", tool="course_write_marker", reason=REASON, den=DEN, dzh=DZH, expect_pass=True)
    results["postpatch"]["E2_reject"] = {"rc": rc, "session_id": s.get("session_id"), "perm": s.get("permission_request_count"),
                                         "target_exists": s.get("target_exists"), "hash": s.get("target_sha256"),
                                         "asked": c.get("approval_asked"), "decided": c.get("approval_decided"),
                                         "tool_results": c.get("tool_result_summary"),
                                         "body_enter": sum(1 for e in ev if e.get("event") == "body-enter"),
                                         "write": sum(1 for e in ev if e.get("event") == "write"), "assert": a2r}
    rd, s, c, ev, rc = acp_case("postpatch", "E2_cancel", ask=True, decision="cancelled", context_mode="c1")
    a2c = assert_case(rd, "postpatch_assert.txt", tool="course_write_marker", reason=REASON, den=DEN, dzh=DZH, expect_pass=True)
    results["postpatch"]["E2_cancel"] = {"rc": rc, "session_id": s.get("session_id"), "perm": s.get("permission_request_count"),
                                         "target_exists": s.get("target_exists"), "hash": s.get("target_sha256"),
                                         "asked": c.get("approval_asked"), "decided": c.get("approval_decided"),
                                         "tool_results": c.get("tool_result_summary"),
                                         "body_enter": sum(1 for e in ev if e.get("event") == "body-enter"),
                                         "write": sum(1 for e in ev if e.get("event") == "write"), "assert": a2c}
    rd, s, c, ev, rc = acp_case("postpatch", "S2_escalation", ask=False, decision="allow-once", context_mode="c1", tool="write",
                               target_rel="marker_s2.txt", target_outside=True, justification=S2_JUST)
    a2s = assert_case(rd, "postpatch_assert.txt", tool="write", reason=S2_REASON, den=S2_DEN, dzh=S2_DZH, expect_pass=True)
    results["postpatch"]["S2_escalation"] = {"rc": rc, "session_id": s.get("session_id"), "perm": s.get("permission_request_count"),
                                             "obs": [(o.get("request_title"), o.get("request_tool_mode_meta")) for o in s.get("permission_observations") or []],
                                             "target_exists": s.get("target_exists"), "hash": s.get("target_sha256"),
                                             "asked": c.get("approval_asked"), "decided": c.get("approval_decided"),
                                             "tool_results": c.get("tool_result_summary"), "assert": a2s}
    results["postpatch"]["E2c"] = {}
    for tag, reason, den, dzh in (("reasonA", "course fixture reason ALPHA", "Allow reasonA", "允许 reasonA"),
                                  ("reasonB", "course fixture reason BETA", "Allow reasonB", "允许 reasonB")):
        for mode in ("c0", "c1"):
            common_ws = os.path.join(FINAL, "postpatch", "E2c", "_shared_ws")
            common_target = os.path.join(common_ws, "marker.txt")
            rd, s, c, ev, rc = acp_case("postpatch", f"E2c/E2c_{mode}_{tag}", ask=True, decision="allow-once", context_mode=mode,
                                       reason=reason, den=den, dzh=dzh, shared_ws=common_ws, shared_target=common_target)
            ac = assert_case(rd, "postpatch_assert.txt", tool="course_write_marker", reason=reason, den=den, dzh=dzh, expect_pass=True)
            results["postpatch"]["E2c"][f"{mode}_{tag}"] = {
                "rc": rc, "session_id": s.get("session_id"), "perm": s.get("permission_request_count"),
                "obs": s.get("permission_observations"), "target_exists": s.get("target_exists"), "hash": s.get("target_sha256"),
                "asked": c.get("approval_asked"), "decided": c.get("approval_decided"), "assert": ac,
            }
    rd, info, rc = e2b_case("postpatch")
    results["postpatch"]["E2b_agent_cast"] = info
    # ---------------- COUNTEREXAMPLES (postpatch) ----------------
    # normal tool no approval
    rd, s, c, ev, rc = acp_case("postpatch", "CX_normal", ask=False, decision="allow-once", context_mode="c1")
    results["counterexamples"]["CX_normal"] = {"rc": rc, "session_id": s.get("session_id"), "perm": s.get("permission_request_count"),
                                               "target_exists": s.get("target_exists"), "hash": s.get("target_sha256"),
                                               "body_enter": sum(1 for e in ev if e.get("event") == "body-enter"),
                                               "write": sum(1 for e in ev if e.get("event") == "write"),
                                               "asked_empty": len(c.get("approval_asked") or []) == 0,
                                               "tool_results": c.get("tool_result_summary")}
    # callId missing fixture
    run_dir = os.path.join(FINAL, "postpatch", "CX_no_callid")
    prep_run_dir(run_dir)
    ws = os.path.join(run_dir, "ws")
    target = os.path.join(ws, "no_callid.txt")
    env = base_env({
        "EXP_TOOL": "course_ask_no_callid", "EXP_TARGET": target, "EXP_CONTENT": "NO_CALLID_SHOULD_NOT_WRITE",
        "EXP_ASK": "0", "EXP_REASON": "missing callId fixture reason",
        "EXP_TRACE_DIR": os.path.join(run_dir, "plugin-trace"),
    })
    cmd = [PY, os.path.join(H, "run_acp_case.py"), "--dsh-home", DSH_HOME, "--cwd", ws, "--out-dir", run_dir,
           "--decision", "allow-once", "--context-mode", "c1", "--target-file", target,
           "--prompt", "RUN final CX no_callid", "--timeout", "120"]
    rc = run_cmd(cmd, cwd=WS, env=env, stdout_path=os.path.join(run_dir, "run-output.json"), stderr_path=os.path.join(run_dir, "run-stderr.txt"))
    run_cmd([PY, os.path.join(H, "collect_session.py"), "--run-dir", run_dir, "--dsh-home", DSH_HOME],
            cwd=WS, env=base_env(), stdout_path=os.path.join(run_dir, "collected.json"), stderr_path=os.path.join(run_dir, "collect-stderr.txt"))
    s = json.load(open(os.path.join(run_dir, "summary.json"), encoding="utf-8"))
    c = json.load(open(os.path.join(run_dir, "collected.json"), encoding="utf-8"))
    results["counterexamples"]["CX_no_callid"] = {"rc": rc, "session_id": s.get("session_id"), "perm": s.get("permission_request_count"),
                                                  "target_exists": s.get("target_exists"), "error": s.get("error"),
                                                  "asked": c.get("approval_asked"), "decided": c.get("approval_decided"),
                                                  "tool_results": c.get("tool_result_summary")}
    # dual session
    rd, ds, rc = dual_case("postpatch")
    results["counterexamples"]["CX_dual"] = {"rc": rc, "sessions": ds.get("sessions"), "perm_count": ds.get("permission_request_count"),
                                             "permission_requests": [
                                                 {"sessionId": ((pr.get("params") or {}).get("sessionId")),
                                                  "toolCall": ((pr.get("params") or {}).get("toolCall")),
                                                  "meta": ((pr.get("params") or {}).get("_meta"))}
                                                 for pr in ds.get("permission_requests") or []
                                             ],
                                             "prompt_results": ds.get("prompt_results"), "targets": ds.get("targets"),
                                             "error": ds.get("error")}

    manifest = {
        "schema_version": 1,
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "workspace": WS,
        "versions": {
            "dsh": "0.2.0-rc.2",
            "node": "v22.23.3",
            "python": sys.version.split()[0],
            "agent_cast_commit": "8ca955e78bd791cf8a4ba7ccb24d9edca396da67",
            "dispatcher_commit": "571ce062586296b7e80b6efbd3ace49cef55b660",
        },
        "hashes": {
            "fixture_plugin": sha256(os.path.join(H, "fixture-plugin.mjs")),
            "dsh_acp_orig": sha256(os.path.join(WS, "patch", "dsh-acp-orig", "lib", "index.js")),
            "dsh_acp_patched": sha256(os.path.join(WS, "patch", "dsh-acp", "lib", "index.js")),
            "patch_diff": sha256(os.path.join(WS, "patch", "dsh-acp-approval-context.diff")),
            "prepatch_profile": sha256(PRE_PROFILE),
            "postpatch_profile": sha256(POST_PROFILE),
        },
        "commands_count": len(commands_log),
        "results": results,
    }
    json.dump(manifest, open(os.path.join(FINAL, "manifest.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    json.dump(commands_log, open(os.path.join(FINAL, "commands.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print(json.dumps({"done": True, "manifest": os.path.join(FINAL, "manifest.json"),
                      "summary": {
                          "pre_E1": results["prepatch"]["E1_allow"],
                          "post_E1": results["postpatch"]["E1_allow"],
                          "CX": {k: {kk: vv for kk, vv in v.items() if kk in ("rc", "perm", "target_exists", "perm_count", "error", "sessions")} for k, v in results["counterexamples"].items()},
                      }}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
