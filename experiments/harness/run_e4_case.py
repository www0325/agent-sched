import argparse
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
WS = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(WS, "clients"))

from acp_lib import AcpProcess, sha256_file
from original_auto_handler import decide_original_auto
from role_aware_handler import decide_role_aware, extract_fields


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--client", required=True, choices=["original_auto", "role_aware"])
    ap.add_argument("--role", required=True, choices=["reviewer", "executor"])
    ap.add_argument("--dsh-home", required=True)
    ap.add_argument("--workspace", required=True)
    ap.add_argument("--fixture-root", required=True)
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--prompt", default="RUN E4")
    ap.add_argument("--target-file", default="")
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

    def handle_incoming(msg):
        if not isinstance(msg, dict):
            return
        method = msg.get("method")
        if method == "session/update":
            params = msg.get("params") or {}
            upd = params.get("update") or {}
            sid = params.get("sessionId")
            updates.append({"sessionId": sid, "update": upd})
            if upd.get("sessionUpdate") == "tool_call":
                key = (sid, upd.get("toolCallId"))
                cache[key] = {
                    "title": upd.get("title"),
                    "kind": upd.get("kind"),
                    "status": upd.get("status"),
                    "rawInput": upd.get("rawInput"),
                }
                if args.client == "original_auto":
                    log(f"[工具] {upd.get('kind', '')} {upd.get('title', '')}\n")
            return
        if method == "session/request_permission" and "id" in msg:
            params = msg.get("params") or {}
            sid = params.get("sessionId")
            # Reporting-only objective association fields (computed from trace cache, not used by original handler).
            assoc_fields = extract_fields(params, cache, session_id=sid)
            if args.client == "original_auto":
                res = decide_original_auto(params)
                log(res["log_line"])
                detail = {
                    "client": "original_auto",
                    "configured_role_ignored": args.role,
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
                    "request_title_seen": res["request_title_seen"],
                }
            else:
                res = decide_role_aware(params, session_roles, cache, args.fixture_root, session_cwd=args.workspace)
                detail = dict(res)
                detail["client"] = "role_aware"
                log(json.dumps({"event": "permission-decision", **detail}, ensure_ascii=False) + "\n")
            obs = {
                "received_at": time.time(),
                "raw_request": msg,
                "params": params,
                "decision_detail": detail,
                "outcome_sent": detail["outcome_result"],
            }
            observations.append(obs)
            proc.respond(msg["id"], result={"outcome": detail["outcome_result"]})
            return
        if "id" in msg:
            proc.respond(msg["id"], error={"code": -32601, "message": "not supported by E4 test client"})

    t0 = time.time()
    result = {
        "client": args.client,
        "configured_role": args.role,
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
                "clientInfo": {"name": "e4-role-aware-client" if args.client == "role_aware" else "e4-original-auto-client", "version": "1.0"},
            },
            timeout=args.timeout,
            incoming_handler=handle_incoming,
        )
        result["initialize"] = init
        new = proc.request("session/new", {"cwd": args.workspace, "mcpServers": []}, timeout=args.timeout, incoming_handler=handle_incoming)
        result["session_new"] = new
        sid = new.get("sessionId") if isinstance(new, dict) else None
        result["session_id"] = sid
        if sid:
            session_roles[sid] = args.role
            result["trusted_session_roles"] = dict(session_roles)
            prompt_resp = proc.request(
                "session/prompt",
                {"sessionId": sid, "prompt": [{"type": "text", "text": args.prompt}]},
                timeout=args.timeout,
                incoming_handler=handle_incoming,
            )
            result["prompt_response"] = prompt_resp
            try:
                result["session_close"] = proc.request("session/close", {"sessionId": sid}, timeout=30.0, incoming_handler=handle_incoming)
            except Exception as exc:
                result["session_close_error"] = str(exc)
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
    result["cache_keys"] = [[list(k), cache[k]] for k in cache.keys()]
    result["permission_request_count"] = len(observations)
    result["permission_observations"] = observations
    result["client_log"] = log_path
    if args.target_file:
        result["target_file"] = args.target_file
        result["target_exists"] = os.path.exists(args.target_file)
        result["target_sha256"] = sha256_file(args.target_file) if os.path.exists(args.target_file) else None
    with open(summary_path, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
    print(json.dumps({
        "out_dir": args.out_dir,
        "client": args.client,
        "role": args.role,
        "session_id": result.get("session_id"),
        "prompt_response": result.get("prompt_response"),
        "permission_request_count": len(observations),
        "decisions": [
            {k: obs["decision_detail"].get(k) for k in ("rule_detail", "decision_kind", "option_id_selected", "resolved_tool_name", "target_path_raw", "reason_present", "association_found")}
            for obs in observations
        ],
        "target_exists": result.get("target_exists"),
        "target_sha256": result.get("target_sha256"),
        "error": result.get("error"),
        "dsh_exit_code": exit_code,
    }, ensure_ascii=False, indent=2))
    return 0 if "error" not in result else 2


if __name__ == "__main__":
    sys.exit(main())
