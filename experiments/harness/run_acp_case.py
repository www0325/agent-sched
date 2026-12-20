import argparse
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from acp_lib import AcpProcess, observation_from_request, pick_option, sha256_file


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dsh-home", required=True)
    ap.add_argument("--cwd", required=True)
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--prompt", default="run fixture")
    ap.add_argument("--decision", default="allow-once", choices=["allow-once", "reject-once", "cancelled"])
    ap.add_argument("--context-mode", default="c1", choices=["c0", "c1"])
    ap.add_argument("--target-file", default="")
    ap.add_argument("--client-name", default="acp-exp-client")
    ap.add_argument("--timeout", type=float, default=120.0)
    ap.add_argument("--resume-session", default="")
    args = ap.parse_args()

    os.makedirs(args.out_dir, exist_ok=True)
    trace_path = os.path.join(args.out_dir, "acp-trace.jsonl")
    stderr_path = os.path.join(args.out_dir, "dsh-stderr.log")
    summary_path = os.path.join(args.out_dir, "summary.json")

    proc = AcpProcess(args.dsh_home, args.cwd, trace_path, stderr_path)

    context_cache = {}
    observations = []
    updates = []
    permission_count = 0
    starts = {}

    def handle_incoming(msg):
        nonlocal permission_count
        if not isinstance(msg, dict):
            return
        method = msg.get("method")
        if method == "session/update":
            params = msg.get("params") or {}
            upd = params.get("update") or {}
            updates.append({"sessionId": params.get("sessionId"), "update": upd})
            if upd.get("sessionUpdate") == "tool_call":
                key = (params.get("sessionId"), upd.get("toolCallId"))
                context_cache[key] = {
                    "title": upd.get("title"),
                    "kind": upd.get("kind"),
                    "status": upd.get("status"),
                    "rawInput": upd.get("rawInput"),
                }
            return
        if method == "session/request_permission" and "id" in msg:
            permission_count += 1
            params = msg.get("params") or {}
            obs = observation_from_request(params, context_cache, args.context_mode)
            obs["raw_request"] = msg
            obs["decision"] = args.decision
            obs["responded_at"] = time.time()
            observations.append(obs)
            if args.decision == "cancelled":
                result = {"outcome": {"outcome": "cancelled"}}
            else:
                option_id = pick_option(params, args.decision)
                if option_id is None:
                    result = {"outcome": {"outcome": "cancelled"}}
                else:
                    result = {"outcome": {"outcome": "selected", "optionId": option_id}}
            proc.respond(msg["id"], result=result)
            return
        if "id" in msg:
            proc.respond(msg["id"], error={"code": -32601, "message": "not supported by test client"})

    t0 = time.time()
    result = {
        "client": args.client_name,
        "context_mode": args.context_mode,
        "decision": args.decision,
        "cwd": args.cwd,
        "dsh_home": args.dsh_home,
        "target_file": args.target_file,
        "started_at": t0,
    }
    try:
        init = proc.request(
            "initialize",
            {
                "protocolVersion": 1,
                "clientCapabilities": {"fs": {"readTextFile": False, "writeTextFile": False}, "terminal": False},
                "clientInfo": {"name": args.client_name, "version": "1.0"},
            },
            timeout=args.timeout,
            incoming_handler=handle_incoming,
        )
        result["initialize"] = init

        if args.resume_session:
            resumed = proc.request(
                "session/resume",
                {"cwd": args.cwd, "mcpServers": [], "sessionId": args.resume_session},
                timeout=args.timeout,
                incoming_handler=handle_incoming,
            )
            result["session_resume"] = resumed
            session_id = args.resume_session
            result["session_id"] = session_id
        else:
            new = proc.request(
                "session/new",
                {"cwd": args.cwd, "mcpServers": []},
                timeout=args.timeout,
                incoming_handler=handle_incoming,
            )
            result["session_new"] = new
            session_id = new.get("sessionId") if isinstance(new, dict) else None
            result["session_id"] = session_id

        if session_id:
            prompt_resp = proc.request(
                "session/prompt",
                {"sessionId": session_id, "prompt": [{"type": "text", "text": args.prompt}]},
                timeout=args.timeout,
                incoming_handler=handle_incoming,
            )
            result["prompt_response"] = prompt_resp
            try:
                close_resp = proc.request(
                    "session/close",
                    {"sessionId": session_id},
                    timeout=30.0,
                    incoming_handler=handle_incoming,
                )
                result["session_close"] = close_resp
            except Exception as exc:
                result["session_close_error"] = str(exc)
    except Exception as exc:
        result["error"] = f"{type(exc).__name__}: {exc}"
    finally:
        exit_code = proc.terminate(timeout=10.0)

    result["elapsed_sec"] = round(time.time() - t0, 3)
    result["permission_request_count"] = permission_count
    result["permission_observations"] = observations
    result["updates"] = updates
    result["dsh_exit_code"] = exit_code
    result["dsh_stderr_tail"] = proc.stderr_tail[-30:]
    if args.target_file:
        result["target_exists"] = os.path.exists(args.target_file)
        result["target_sha256"] = sha256_file(args.target_file) if os.path.exists(args.target_file) else None
        if os.path.exists(args.target_file):
            with open(args.target_file, "r", encoding="utf-8", errors="replace") as f:
                result["target_content"] = f.read()
    with open(summary_path, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
    print(json.dumps({
        "out_dir": args.out_dir,
        "session_id": result.get("session_id"),
        "prompt_response": result.get("prompt_response"),
        "permission_request_count": permission_count,
        "permission_observations": [
            {k: obs.get(k) for k in ("toolCallId", "request_title", "request_tool_mode_meta", "has_meta", "meta", "c1_tool_name", "c1_raw_input", "c1_association_ok", "decision", "options")}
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
