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
from context_aware_handler import decide_context_aware


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--scenario", required=True)
    ap.add_argument("--group", required=True)
    ap.add_argument("--dsh-home", required=True)
    ap.add_argument("--workspace", required=True)
    ap.add_argument("--fixture-root", required=True)
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--target-file", required=True)
    ap.add_argument("--prompts-file", required=True)
    ap.add_argument("--timeout", type=float, default=120.0)
    args = ap.parse_args()

    os.makedirs(args.out_dir, exist_ok=True)
    prompts = json.load(open(args.prompts_file, encoding="utf-8"))
    trace_path = os.path.join(args.out_dir, "acp-trace.jsonl")
    stderr_path = os.path.join(args.out_dir, "dsh-stderr.log")
    log_path = os.path.join(args.out_dir, "context-client.log")
    summary_path = os.path.join(args.out_dir, "summary.json")
    proc = AcpProcess(args.dsh_home, args.workspace, trace_path, stderr_path)
    cache = {}
    updates = []
    observations = []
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
                cache[(sid, upd.get("toolCallId"))] = {
                    "title": upd.get("title"),
                    "kind": upd.get("kind"),
                    "status": upd.get("status"),
                    "rawInput": upd.get("rawInput"),
                }
            return
        if method == "session/request_permission" and "id" in msg:
            params = msg.get("params") or {}
            sid = params.get("sessionId")
            detail = decide_context_aware(params, cache, args.fixture_root, session_id=sid)
            detail["scenario"] = args.scenario
            detail["group"] = args.group
            log(json.dumps({"event": "permission-decision", **detail}, ensure_ascii=False) + "\n")
            obs = {
                "received_at": time.time(),
                "session_id": sid,
                "raw_request": msg,
                "params": params,
                "decision_detail": detail,
                "outcome_sent": detail["outcome_result"],
            }
            observations.append(obs)
            proc.respond(msg["id"], result={"outcome": detail["outcome_result"]})
            return
        if "id" in msg:
            proc.respond(msg["id"], error={"code": -32601, "message": "not supported by E4 context test client"})

    t0 = time.time()
    result = {
        "scenario": args.scenario,
        "group": args.group,
        "workspace": args.workspace,
        "fixture_root": args.fixture_root,
        "target_file": args.target_file,
        "prompts": prompts,
        "started_at": t0,
    }
    try:
        result["initialize"] = proc.request(
            "initialize",
            {
                "protocolVersion": 1,
                "clientCapabilities": {"fs": {"readTextFile": False, "writeTextFile": False}, "terminal": False},
                "clientInfo": {"name": "e4-context-strong-baseline-client", "version": "1.0"},
            },
            timeout=args.timeout,
            incoming_handler=handle_incoming,
        )
        new = proc.request("session/new", {"cwd": args.workspace, "mcpServers": []}, timeout=args.timeout, incoming_handler=handle_incoming)
        result["session_new"] = new
        sid = new.get("sessionId")
        result["session_id"] = sid
        turn_results = []
        if sid:
            for idx, prompt_text in enumerate(prompts, 1):
                turn_results.append({
                    "turn_request_index": idx,
                    "prompt": prompt_text,
                    "response": proc.request(
                        "session/prompt",
                        {"sessionId": sid, "prompt": [{"type": "text", "text": prompt_text}]},
                        timeout=args.timeout,
                        incoming_handler=handle_incoming,
                    ),
                })
            result["turn_results"] = turn_results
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
    result["target_exists"] = os.path.exists(args.target_file)
    result["target_sha256"] = sha256_file(args.target_file) if os.path.exists(args.target_file) else None
    with open(summary_path, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
    print(json.dumps({
        "scenario": args.scenario,
        "group": args.group,
        "session_id": sid,
        "turn_count": len(result.get("turn_results") or []),
        "turn_stop_reasons": [t.get("response", {}).get("stopReason") for t in result.get("turn_results") or []],
        "permission_request_count": len(observations),
        "decisions": [
            {k: o["decision_detail"].get(k) for k in ("rule_detail", "decision_kind", "option_id_selected", "resolved_tool_name", "target_path_raw", "reason_present", "reason_source", "reason_classified_state", "association_found", "meta_reason")}
            for o in observations
        ],
        "target_exists": result.get("target_exists"),
        "target_sha256": result.get("target_sha256"),
        "error": result.get("error"),
        "dsh_exit_code": exit_code,
    }, ensure_ascii=False, indent=2))
    return 0 if "error" not in result else 2


if __name__ == "__main__":
    sys.exit(main())
