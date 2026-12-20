import argparse
import json
import sys


def check_obs(obs, expect_tool, expect_reason=None, expect_display=None):
    problems = []
    params = (obs.get("raw_request") or {}).get("params") or {}
    tool_call = params.get("toolCall") or {}
    meta = params.get("_meta") or {}
    dsh = meta.get("dsh/approval") if isinstance(meta, dict) else None
    if tool_call.get("title") != expect_tool:
        problems.append(f"toolCall.title expected {expect_tool!r}, got {tool_call.get('title')!r}")
    if not isinstance(dsh, dict):
        problems.append("_meta['dsh/approval'] missing")
    else:
        if dsh.get("toolName") != expect_tool:
            problems.append(f"_meta['dsh/approval'].toolName expected {expect_tool!r}, got {dsh.get('toolName')!r}")
        if expect_reason is not None and dsh.get("reason") != expect_reason:
            problems.append(f"_meta['dsh/approval'].reason expected {expect_reason!r}, got {dsh.get('reason')!r}")
        if expect_display is not None:
            dr = dsh.get("displayReason")
            if not isinstance(dr, dict):
                problems.append("_meta['dsh/approval'].displayReason missing")
            else:
                for k, v in expect_display.items():
                    if dr.get(k) != v:
                        problems.append(f"_meta['dsh/approval'].displayReason.{k} expected {v!r}, got {dr.get(k)!r}")
    opts = [(o.get("optionId"), o.get("kind")) for o in (params.get("options") or [])]
    if opts != [("allow-once", "allow_once"), ("reject-once", "reject_once")]:
        problems.append(f"options changed unexpectedly: {opts}")
    return problems


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--run-dir", required=True)
    ap.add_argument("--expect-tool", required=True)
    ap.add_argument("--expect-reason", default=None)
    ap.add_argument("--expect-display-en", default=None)
    ap.add_argument("--expect-display-zh", default=None)
    ap.add_argument("--expect-count", type=int, default=1)
    args = ap.parse_args()

    import os
    with open(os.path.join(args.run_dir, "summary.json"), encoding="utf-8") as f:
        summary = json.load(f)
    obs_list = summary.get("permission_observations") or []
    problems = []
    if len(obs_list) != args.expect_count:
        problems.append(f"permission observation count expected {args.expect_count}, got {len(obs_list)}")
    display = {}
    if args.expect_display_en is not None:
        display["en"] = args.expect_display_en
    if args.expect_display_zh is not None:
        display["zh"] = args.expect_display_zh
    for idx, obs in enumerate(obs_list):
        for p in check_obs(obs, args.expect_tool, args.expect_reason, display or None):
            problems.append(f"obs[{idx}]: {p}")
    if problems:
        print(json.dumps({"passed": False, "run_dir": args.run_dir, "expect_tool": args.expect_tool, "problems": problems}, ensure_ascii=False, indent=2))
        return 1
    print(json.dumps({"passed": True, "run_dir": args.run_dir, "expect_tool": args.expect_tool, "observation_count": len(obs_list)}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
