import argparse
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from acp_lib import AcpProcess, pick_option, sha256_file


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dsh-home", required=True)
    ap.add_argument("--base-dir", required=True)
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--timeout", type=float, default=120.0)
    args = ap.parse_args()

    os.makedirs(args.out_dir, exist_ok=True)
    sA = os.path.join(args.base_dir, "sA")
    sB = os.path.join(args.base_dir, "sB")
    os.makedirs(sA, exist_ok=True)
    os.makedirs(sB, exist_ok=True)
    trace_path = os.path.join(args.out_dir, "acp-trace.jsonl")
    stderr_path = os.path.join(args.out_dir, "dsh-stderr.log")
    proc = AcpProcess(args.dsh_home, args.base_dir, trace_path, stderr_path)

    updates = []
    permission_requests = []
    permission_responses = []
    prompt_results = {}
    pending_prompts = {}

    def handle(msg, respond_permission_now=False):
        if not isinstance(msg, dict):
            return
        method = msg.get("method")
        if method == "session/update":
            params = msg.get("params") or {}
            updates.append({"sessionId": params.get("sessionId"), "update": params.get("update")})
            return
        if method == "session/request_permission" and "id" in msg:
            params = msg.get("params") or {}
            permission_requests.append({"raw": msg, "params": params, "received_at": time.time()})
            if respond_permission_now:
                respond_permission(msg)
            return
        if "id" in msg and "method" in msg:
            proc.respond(msg["id"], error={"code": -32601, "message": "not supported by test client"})

    def respond_permission(msg):
        params = msg.get("params") or {}
        opt_id = pick_option(params, "allow-once") or "allow-once"
        result = {"outcome": {"outcome": "selected", "optionId": opt_id}}
        proc.respond(msg["id"], result=result)
        permission_responses.append({"id": msg["id"], "sessionId": params.get("sessionId"), "optionId": opt_id, "responded_at": time.time()})

    result = {
        "base_dir": args.base_dir,
        "dsh_home": args.dsh_home,
        "started_at": time.time(),
    }
    try:
        init = proc.request(
            "initialize",
            {
                "protocolVersion": 1,
                "clientCapabilities": {"fs": {"readTextFile": False, "writeTextFile": False}, "terminal": False},
                "clientInfo": {"name": "acp-dual-client", "version": "1.0"},
            },
            timeout=args.timeout,
            incoming_handler=handle,
        )
        result["initialize"] = init
        newA = proc.request("session/new", {"cwd": sA, "mcpServers": []}, timeout=args.timeout, incoming_handler=handle)
        newB = proc.request("session/new", {"cwd": sB, "mcpServers": []}, timeout=args.timeout, incoming_handler=handle)
        sidA = newA.get("sessionId")
        sidB = newB.get("sessionId")
        result["sessions"] = {"alpha": sidA, "beta": sidB}
        result["session_new"] = {"alpha": newA, "beta": newB}

        prompts = {
            "alpha": {"sessionId": sidA, "prompt": [{"type": "text", "text": "CASE=alpha TOOL=course_write_marker"}]},
            "beta": {"sessionId": sidB, "prompt": [{"type": "text", "text": "CASE=beta TOOL=write"}]},
        }
        for label, params in prompts.items():
            rid = proc.next_id
            proc.next_id += 1
            proc.send({"id": rid, "method": "session/prompt", "params": params})
            pending_prompts[rid] = label

        deadline = time.time() + args.timeout
        while pending_prompts:
            if time.time() > deadline:
                raise TimeoutError("timeout waiting for prompts/permissions")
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
                handle(msg)
                continue
            if isinstance(msg, dict) and msg.get("method") == "session/request_permission" and "id" in msg:
                handle(msg, respond_permission_now=False)
                if len(permission_requests) >= 2 and not permission_responses:
                    for req in permission_requests:
                        respond_permission(req["raw"])
                continue
            handle(msg)

        # Close both sessions through the protocol.
        close_results = {}
        for label in ("alpha", "beta"):
            sid = result["sessions"][label]
            try:
                close_results[label] = proc.request("session/close", {"sessionId": sid}, timeout=30.0, incoming_handler=handle)
            except Exception as exc:
                close_results[label] = {"__error__": str(exc)}
        result["session_close"] = close_results
        result["prompt_results"] = prompt_results
    except Exception as exc:
        result["error"] = f"{type(exc).__name__}: {exc}"
    finally:
        exit_code = proc.terminate(timeout=10.0)

    result["elapsed_sec"] = round(time.time() - result["started_at"], 3)
    result["dsh_exit_code"] = exit_code
    result["dsh_stderr_tail"] = proc.stderr_tail[-30:]
    result["updates"] = updates
    result["permission_request_count"] = len(permission_requests)
    result["permission_requests"] = permission_requests
    result["permission_responses"] = permission_responses
    result["targets"] = {}
    target_dir = os.environ.get("EXP_TARGET_DIR") or os.path.join(args.base_dir, "outside")
    for name in ("marker_alpha.txt", "marker_beta.txt"):
        path = os.path.join(target_dir, name)
        result["targets"][name] = {
            "path": path,
            "exists": os.path.exists(path),
            "sha256": sha256_file(path) if os.path.exists(path) else None,
        }
    with open(os.path.join(args.out_dir, "summary.json"), "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
    print(json.dumps({
        "out_dir": args.out_dir,
        "sessions": result.get("sessions"),
        "prompt_results": result.get("prompt_results"),
        "permission_request_count": len(permission_requests),
        "permission_requests": [
            {
                "sessionId": (pr["params"] or {}).get("sessionId"),
                "toolCall": (pr["params"] or {}).get("toolCall"),
                "meta": (pr["params"] or {}).get("_meta"),
            }
            for pr in permission_requests
        ],
        "targets": result["targets"],
        "error": result.get("error"),
        "dsh_exit_code": exit_code,
    }, ensure_ascii=False, indent=2))
    return 0 if "error" not in result else 2


if __name__ == "__main__":
    sys.exit(main())
