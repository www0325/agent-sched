import argparse
import glob
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
WS = os.path.dirname(HERE)
sys.path.insert(0, HERE)
from acp_lib import AcpProcess, sha256_file

PROMPTS = {
    "basic": "E0_SUBAGENT_PARENT_BASIC",
    "child_write": "E0_SUBAGENT_PARENT_WRITE",
    "fork": "E0_SUBAGENT_PARENT_FORK",
}


def parse_session(path):
    if not path or not os.path.exists(path):
        return None, []
    events = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                events.append(json.loads(line))
            except ValueError:
                pass
    header = events[0] if events else None
    return header, events


def find_session_files(dsh_home):
    return glob.glob(os.path.join(dsh_home, "sessions", "**", "session.v4.jsonl*"), recursive=True)


def summarize_events(events):
    out = {"event_counts": {}, "tool_calls": [], "tool_results": [], "approval_asked": [], "approval_decided": [], "assistant_messages": [], "turn_ends": []}
    for ev in events:
        t = ev.get("type")
        out["event_counts"][t] = out["event_counts"].get(t, 0) + 1
        if t == "tool/call":
            out["tool_calls"].append(ev.get("data"))
        elif t == "tool/result":
            msg = (ev.get("data") or {}).get("message") or {}
            out["tool_results"].append({
                "toolCallId": msg.get("toolCallId"),
                "isError": msg.get("isError"),
                "text": " ".join(b.get("text", "") for b in (msg.get("content") or []) if b.get("type") == "text")[:800],
            })
        elif t == "approval/asked":
            out["approval_asked"].append(ev.get("data"))
        elif t == "approval/decided":
            out["approval_decided"].append(ev.get("data"))
        elif t == "assistant/message":
            content = ((ev.get("data") or {}).get("message") or {}).get("content") or []
            out["assistant_messages"].append(content)
        elif t == "turn/end":
            out["turn_ends"].append(ev.get("data"))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--scenario", required=True, choices=["basic", "child_write", "fork"])
    ap.add_argument("--dsh-home", required=True)
    ap.add_argument("--workspace", required=True)
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--target-file", default="")
    ap.add_argument("--timeout", type=float, default=120.0)
    args = ap.parse_args()

    os.makedirs(args.out_dir, exist_ok=True)
    trace_path = os.path.join(args.out_dir, "acp-trace.jsonl")
    stderr_path = os.path.join(args.out_dir, "dsh-stderr.log")
    proc = AcpProcess(args.dsh_home, args.workspace, trace_path, stderr_path)
    updates = []
    permission_requests = []

    def handle_incoming(msg):
        if not isinstance(msg, dict):
            return
        method = msg.get("method")
        if method == "session/update":
            params = msg.get("params") or {}
            updates.append({"sessionId": params.get("sessionId"), "update": params.get("update")})
            return
        if method == "session/request_permission" and "id" in msg:
            permission_requests.append(msg)
            params = msg.get("params") or {}
            opts = params.get("options") or []
            reject = next((o for o in opts if o.get("kind") == "reject_once"), None)
            if reject:
                proc.respond(msg["id"], result={"outcome": {"outcome": "selected", "optionId": reject.get("optionId")}})
            else:
                proc.respond(msg["id"], result={"outcome": {"outcome": "cancelled"}})
            return
        if "id" in msg:
            proc.respond(msg["id"], error={"code": -32601, "message": "not supported by E0 subagent test client"})

    t0 = time.time()
    result = {"scenario": args.scenario, "dsh_home": args.dsh_home, "workspace": args.workspace, "started_at": t0}
    try:
        init = proc.request("initialize", {"protocolVersion": 1, "clientCapabilities": {"fs": {"readTextFile": False, "writeTextFile": False}, "terminal": False}, "clientInfo": {"name": "e0-subagent-test-client", "version": "1.0"}}, timeout=args.timeout, incoming_handler=handle_incoming)
        result["initialize"] = init
        new = proc.request("session/new", {"cwd": args.workspace, "mcpServers": []}, timeout=args.timeout, incoming_handler=handle_incoming)
        result["session_new"] = new
        sid = new.get("sessionId")
        result["session_id"] = sid
        if sid:
            result["prompt_response"] = proc.request("session/prompt", {"sessionId": sid, "prompt": [{"type": "text", "text": PROMPTS[args.scenario]}]}, timeout=args.timeout, incoming_handler=handle_incoming)
            # Find child session files whose header parentSession == parent sid.
            child_files = []
            for _ in range(20):
                child_files = []
                for f in find_session_files(args.dsh_home):
                    header, _ = parse_session(f)
                    if header and header.get("parentSession") == sid:
                        child_files.append(f)
                if child_files:
                    break
                time.sleep(0.15)
            child_ids = []
            for f in child_files:
                header, _ = parse_session(f)
                if header and header.get("id"):
                    child_ids.append(header["id"])
            result["child_session_ids"] = child_ids
            try:
                result["session_close"] = proc.request("session/close", {"sessionId": sid}, timeout=30.0, incoming_handler=handle_incoming)
            except Exception as exc:
                result["session_close_error"] = str(exc)
            try:
                result["session_list_after_close"] = proc.request("session/list", {"cwd": args.workspace}, timeout=30.0, incoming_handler=handle_incoming)
            except Exception as exc:
                result["session_list_error"] = str(exc)
            resume_results = {}
            for cid in child_ids:
                try:
                    resume_results[cid] = proc.request("session/resume", {"sessionId": cid, "cwd": args.workspace, "mcpServers": []}, timeout=30.0, incoming_handler=handle_incoming)
                except Exception as exc:
                    resume_results[cid] = {"__exception__": str(exc)}
            result["child_resume_results"] = resume_results
            result["_child_files"] = child_files
    except Exception as exc:
        result["error"] = f"{type(exc).__name__}: {exc}"
    finally:
        exit_code = proc.terminate(timeout=10.0)

    result["elapsed_sec"] = round(time.time() - t0, 3)
    result["dsh_exit_code"] = exit_code
    result["dsh_stderr_tail"] = proc.stderr_tail[-30:]
    result["updates"] = updates
    result["permission_request_count"] = len(permission_requests)
    result["unexpected_permission_requests"] = permission_requests
    # Save session copies and summaries.
    sid = result.get("session_id")
    parent_path = None
    if sid:
        for f in find_session_files(args.dsh_home):
            header, _ = parse_session(f)
            if header and header.get("id") == sid:
                parent_path = f
                break
    sessions_out = {}
    if parent_path:
        dst = os.path.join(args.out_dir, "session_parent.jsonl")
        open(dst, "wb").write(open(parent_path, "rb").read())
        header, events = parse_session(dst)
        sessions_out["parent"] = {"path": dst, "header": header, "summary": summarize_events(events), "sha256": sha256_file(dst)}
    child_files = result.pop("_child_files", [])
    os.makedirs(os.path.join(args.out_dir, "child_sessions"), exist_ok=True)
    for i, f in enumerate(child_files):
        header, _ = parse_session(f)
        cid = (header or {}).get("id", f"child{i}")
        dst = os.path.join(args.out_dir, "child_sessions", f"{cid}.jsonl")
        open(dst, "wb").write(open(f, "rb").read())
        h2, events = parse_session(dst)
        sessions_out[cid] = {"path": dst, "header": h2, "summary": summarize_events(events), "sha256": sha256_file(dst)}
    result["sessions"] = sessions_out
    ev_file = os.path.join(args.out_dir, "plugin-trace", "fixture-events.jsonl")
    result["plugin_events"] = [json.loads(l) for l in open(ev_file, encoding="utf-8") if l.strip()] if os.path.exists(ev_file) else []
    if args.target_file:
        result["target_file"] = args.target_file
        result["target_exists"] = os.path.exists(args.target_file)
        result["target_sha256"] = sha256_file(args.target_file) if os.path.exists(args.target_file) else None
    json.dump(result, open(os.path.join(args.out_dir, "summary.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print(json.dumps({
        "scenario": args.scenario,
        "workspace": args.workspace,
        "out_dir": args.out_dir,
        "session_id": sid,
        "child_session_ids": result.get("child_session_ids"),
        "prompt_response": result.get("prompt_response"),
        "permission_request_count": result.get("permission_request_count"),
        "session_list_after_close": result.get("session_list_after_close"),
        "child_resume_results": result.get("child_resume_results"),
        "parent_summary": (sessions_out.get("parent") or {}).get("summary"),
        "child_summaries": {k: v for k, v in sessions_out.items() if k != "parent"},
        "target_exists": result.get("target_exists"),
        "error": result.get("error"),
    }, ensure_ascii=False, indent=2)[:8000])
    return 0 if "error" not in result else 2


if __name__ == "__main__":
    sys.exit(main())
