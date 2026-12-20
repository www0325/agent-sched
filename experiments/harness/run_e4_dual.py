import argparse
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
WS = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(WS, "clients"))

from acp_lib import AcpProcess
from original_auto_handler import decide_original_auto
from role_aware_handler import decide_role_aware, extract_fields


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--client", required=True, choices=["original_auto", "role_aware"])
    ap.add_argument("--alpha-role", default="reviewer")
    ap.add_argument("--beta-role", default="executor")
    ap.add_argument("--dsh-home", required=True)
    ap.add_argument("--workspace", required=True)
    ap.add_argument("--fixture-root", required=True)
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--timeout", type=float, default=120.0)
    args = ap.parse_args()

    os.makedirs(args.out_dir, exist_ok=True)
    trace_path = os.path.join(args.out_dir, "acp-trace.jsonl")
    stderr_path = os.path.join(args.out_dir, "dsh-stderr.log")
    log_path = os.path.join(args.out_dir, "original-client.log" if args.client == "original_auto" else "role-client.log")
    summary_path = os.path.join(args.out_dir, "summary.json")
    proc = AcpProcess(args.dsh_home, args.workspace, trace_path, stderr_path)

    cache = {}
    updates = []
    observations = []
    session_roles = {}
    log_fp = open(log_path, "w", encoding="utf-8")

    def log(line):
        log_fp.write(line)
        log_fp.flush()

    def note_update(msg):
        params = msg.get("params") or {}
        upd = params.get("update") or {}
        sid = params.get("sessionId")
        updates.append({"sessionId": sid, "update": upd})
        if upd.get("sessionUpdate") == "tool_call":
            cache[(sid, upd.get("toolCallId"))] = {
                "title": upd.get("title"),
                "kind": upd.get("kind"),
                "status": upd.get("status"),
                "rawInput": upd.get("rawInput"),
            }
            if args.client == "original_auto":
                log(f"[工具] {upd.get('kind', '')} {upd.get('title', '')}\n")

    def make_decision(msg):
        params = msg.get("params") or {}
        sid = params.get("sessionId")
        assoc_fields = extract_fields(params, cache, session_id=sid)
        if args.client == "original_auto":
            res = decide_original_auto(params)
            log(res["log_line"])
            detail = {
                "client": "original_auto",
                "configured_role_ignored": session_roles.get(sid),
                "role_effective": None,
                "session_id": sid,
                "tool_call_id": assoc_fields["tool_call_id"],
                "request_title": assoc_fields["request_title"],
                "dsh_approval_meta": assoc_fields["dsh_approval_meta"],
                "resolved_tool_name": assoc_fields["title_tool_name"] or assoc_fields["meta_tool_name"] or assoc_fields["cached_tool_name"],
                "cached_tool_name": assoc_fields["cached_tool_name"],
                "cached_raw_input": assoc_fields["cached_raw_input"],
                "target_path_raw": assoc_fields["target_path_raw"],
                "reason_present": assoc_fields["reason_present"],
                "reason_source": assoc_fields["reason_source"],
                "meta_reason": assoc_fields["meta_reason"],
                "association_found": assoc_fields["cached_tool_update"] is not None,
                "association_key": [sid, assoc_fields["tool_call_id"]],
                "decision_kind": res["decision_kind"],
                "rule_detail": res["rule_detail"],
                "option_id_selected": res["option_id_selected"],
                "outcome_result": res["outcome_result"],
                "options": assoc_fields["options"],
            }
        else:
            res = decide_role_aware(params, session_roles, cache, args.fixture_root, session_cwd=args.workspace)
            detail = dict(res)
            detail["client"] = "role_aware"
            log(json.dumps({"event": "permission-decision", **detail}, ensure_ascii=False) + "\n")
        return detail

    t0 = time.time()
    result = {
        "client": args.client,
        "alpha_configured_role": args.alpha_role,
        "beta_configured_role": args.beta_role,
        "workspace": args.workspace,
        "fixture_root": args.fixture_root,
        "dsh_home": args.dsh_home,
        "started_at": t0,
    }
    try:
        init = proc.request(
            "initialize",
            {
                "protocolVersion": 1,
                "clientCapabilities": {"fs": {"readTextFile": False, "writeTextFile": False}, "terminal": False},
                "clientInfo": {"name": "e4-dual-role-aware-client" if args.client == "role_aware" else "e4-dual-original-auto-client", "version": "1.0"},
            },
            timeout=args.timeout,
        )
        result["initialize"] = init
        newA = proc.request("session/new", {"cwd": args.workspace, "mcpServers": []}, timeout=args.timeout)
        newB = proc.request("session/new", {"cwd": args.workspace, "mcpServers": []}, timeout=args.timeout)
        sidA = newA.get("sessionId")
        sidB = newB.get("sessionId")
        result["sessions"] = {"alpha": sidA, "beta": sidB}
        session_roles[sidA] = args.alpha_role
        session_roles[sidB] = args.beta_role
        result["trusted_session_roles"] = dict(session_roles)

        pending_prompts = {}
        for label, sid in (("alpha", sidA), ("beta", sidB)):
            rid = proc.next_id
            proc.next_id += 1
            proc.send({
                "id": rid,
                "method": "session/prompt",
                "params": {"sessionId": sid, "prompt": [{"type": "text", "text": f"CASE={label}"}]},
            })
            pending_prompts[rid] = label
        prompt_results = {}
        responded_permissions = False
        pending_permission_msgs = []
        deadline = time.time() + args.timeout
        while pending_prompts:
            if time.time() > deadline:
                raise TimeoutError("timeout waiting for dual prompts/permissions")
            try:
                msg = proc.queue.get(timeout=1.0)
            except Exception:
                if proc.proc.poll() is not None and proc.closed:
                    raise RuntimeError(f"DSH exited early: exit={proc.proc.returncode} stderr={proc.stderr_tail[-5:]}")
                continue
            if msg is None:
                raise RuntimeError("DSH closed stdout while dual prompts active")
            if isinstance(msg, dict) and msg.get("id") in pending_prompts and "method" not in msg:
                label = pending_prompts.pop(msg["id"])
                prompt_results[label] = msg.get("result") if "error" not in msg else {"__error__": msg.get("error")}
                continue
            if isinstance(msg, dict) and msg.get("method") == "session/update":
                note_update(msg)
                continue
            if isinstance(msg, dict) and msg.get("method") == "session/request_permission" and "id" in msg:
                pending_permission_msgs.append(msg)
                if len(pending_permission_msgs) >= 2 and not responded_permissions:
                    for pm in pending_permission_msgs:
                        detail = make_decision(pm)
                        obs = {
                            "received_at": time.time(),
                            "session_id": (pm.get("params") or {}).get("sessionId"),
                            "raw_request": pm,
                            "params": pm.get("params") or {},
                            "decision_detail": detail,
                            "outcome_sent": detail["outcome_result"],
                        }
                        observations.append(obs)
                        proc.respond(pm["id"], result={"outcome": detail["outcome_result"]})
                    responded_permissions = True
                continue
            if isinstance(msg, dict) and msg.get("method") and "id" in msg:
                proc.respond(msg["id"], error={"code": -32601, "message": "not supported by E4 dual test client"})
        result["prompt_results"] = prompt_results
        # Close both sessions.
        close_results = {}
        for label, sid in (("alpha", sidA), ("beta", sidB)):
            try:
                close_results[label] = proc.request("session/close", {"sessionId": sid}, timeout=30.0)
            except Exception as exc:
                close_results[label] = {"__error__": str(exc)}
        result["session_close"] = close_results
    except Exception as exc:
        result["error"] = f"{type(exc).__name__}: {exc}"
    finally:
        exit_code = proc.terminate(timeout=10.0)
        try:
            log_fp.close()
        except OSError:
            pass

    result["elapsed_sec"] = round(time.time() - t0, 3)
    result["dsh_exit_code"] = exit_code
    result["dsh_stderr_tail"] = proc.stderr_tail[-30:]
    result["updates"] = updates
    result["permission_request_count"] = len(observations)
    result["permission_observations"] = observations
    result["client_log"] = log_path
    with open(summary_path, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
    print(json.dumps({
        "out_dir": args.out_dir,
        "client": args.client,
        "sessions": result.get("sessions"),
        "prompt_results": result.get("prompt_results"),
        "permission_request_count": len(observations),
        "observations": [
            {
                "sessionId": o["session_id"],
                "toolCallId": o["decision_detail"].get("tool_call_id"),
                "role": o["decision_detail"].get("role") or o["decision_detail"].get("configured_role_ignored"),
                "rule_detail": o["decision_detail"].get("rule_detail"),
                "resolved_tool_name": o["decision_detail"].get("resolved_tool_name"),
                "target_path_raw": o["decision_detail"].get("target_path_raw"),
                "association_found": o["decision_detail"].get("association_found"),
            }
            for o in observations
        ],
        "error": result.get("error"),
        "dsh_exit_code": exit_code,
    }, ensure_ascii=False, indent=2))
    return 0 if "error" not in result else 2


if __name__ == "__main__":
    sys.exit(main())
