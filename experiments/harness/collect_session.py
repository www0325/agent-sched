import argparse, json, os, shutil, hashlib, glob

def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(65536), b""):
            h.update(b)
    return h.hexdigest()

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--run-dir", required=True)
    ap.add_argument("--dsh-home", required=True)
    args = ap.parse_args()
    summary_path = os.path.join(args.run_dir, "summary.json")
    with open(summary_path, encoding="utf-8") as f:
        summary = json.load(f)
    sid = summary.get("session_id")
    if not sid:
        print("no session_id in summary")
        return 1
    matches = glob.glob(os.path.join(args.dsh_home, "sessions", "**", sid, "session.v4.jsonl*"), recursive=True)
    if not matches:
        print("session file not found for", sid)
        return 1
    src = matches[0]
    dst = os.path.join(args.run_dir, "session.jsonl")
    shutil.copyfile(src, dst)
    events = []
    with open(dst, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                events.append(json.loads(line))
            except ValueError:
                pass
    highlighted = {}
    for ev in events:
        t = ev.get("type")
        if t in ("approval/asked", "approval/decided", "tool/call", "tool/result", "turn/end", "request/header"):
            highlighted.setdefault(t, []).append(ev)
    summary["session_file_raw"] = src
    summary["session_file_copy"] = dst
    summary["session_file_sha256"] = sha256(dst)
    summary["session_event_counts"] = {}
    for ev in events:
        t = ev.get("type")
        summary["session_event_counts"][t] = summary["session_event_counts"].get(t, 0) + 1
    summary["approval_asked"] = highlighted.get("approval/asked", [])
    summary["approval_decided"] = highlighted.get("approval/decided", [])
    summary["tool_results"] = [ev.get("data") for ev in highlighted.get("tool/result", [])]
    summary["tool_calls"] = [ev.get("data") for ev in highlighted.get("tool/call", [])]
    summary["turn_ends"] = [ev.get("data") for ev in highlighted.get("turn/end", [])]
    summary["session_header"] = events[0] if events else None
    with open(summary_path, "w", encoding="utf-8") as f:
        json.dump(summary, f, ensure_ascii=False, indent=2)
    print(json.dumps({
        "session_file": dst,
        "sha256": summary["session_file_sha256"],
        "event_counts": summary["session_event_counts"],
        "approval_asked": summary["approval_asked"],
        "approval_decided": summary["approval_decided"],
        "tool_result_summary": [
            {"callId": (tr or {}).get("message", {}).get("toolCallId"), "isError": (tr or {}).get("message", {}).get("isError"), "text": " ".join(b.get("text","") for b in ((tr or {}).get("message", {}).get("content") or []) if b.get("type")=="text")[:200]}
            for tr in summary["tool_results"]
        ],
        "turn_ends": summary["turn_ends"],
    }, ensure_ascii=False, indent=2))
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
