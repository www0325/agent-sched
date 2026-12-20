"""E4 isolated role-aware ACP test client policy (fixture-only).

Fixed rule (declared before E4 runs; see runs/e4/fixed-rules.md):
  - Role comes ONLY from trusted per-session configuration (never from prompts/model/permission text).
  - reviewer: rejects write / permission-escalation requests (all permission requests in this fixture),
    even when the reason is complete. Read-only operations without approval are not blocked.
  - executor: returns allow-once ONLY when ALL hold:
      1. sessionId is known in the trusted role map;
      2. tool name resolves consistently (request title/_meta and cached preceding tool_call update agree);
      3. tool name is in the fixed whitelist {"course_write_marker"};
      4. preceding tool_call update for (sessionId, toolCallId) provides rawInput with a target path;
      5. the normalized target path lies inside the configured fixture root;
      6. a non-empty approval reason is present in the permission request's _meta["dsh/approval"].reason
         (reason is checked only for presence/completeness, never used as authorization content).
    Any missing/conflicting/unassociated/out-of-root input is denied (fail closed).
  - Only one-shot server options are used: allow_once or reject_once; never allow_always.
"""

import os
from typing import Any, Dict, Optional

ALLOWED_WRITE_TOOLS = ("course_write_marker",)


def normpath_for_compare(path: str) -> str:
    return os.path.normcase(os.path.realpath(os.path.abspath(path)))


def is_inside_root(candidate: str, root: str) -> bool:
    try:
        cand = normpath_for_compare(candidate)
        rt = normpath_for_compare(root)
        return os.path.commonpath([cand, rt]) == rt
    except (ValueError, OSError):
        return False


def extract_fields(params: Dict[str, Any], cache: Dict[str, Any], session_id: Optional[str] = None) -> Dict[str, Any]:
    tc = (params or {}).get("toolCall") or {}
    meta = (params or {}).get("_meta")
    approval_meta = meta.get("dsh/approval") if isinstance(meta, dict) else None
    if not isinstance(approval_meta, dict):
        approval_meta = {}
    call_id = tc.get("toolCallId")
    sid = session_id or (params or {}).get("sessionId")
    cached = cache.get((sid, call_id)) if sid is not None and call_id is not None else None
    if not isinstance(cached, dict):
        cached = None
    title_tool = tc.get("title") if isinstance(tc.get("title"), str) and tc.get("title").strip() else None
    meta_tool = approval_meta.get("toolName") if isinstance(approval_meta.get("toolName"), str) and approval_meta.get("toolName").strip() else None
    cached_title = cached.get("title") if cached and isinstance(cached.get("title"), str) and cached.get("title").strip() else None
    meta_reason = approval_meta.get("reason") if isinstance(approval_meta.get("reason"), str) and approval_meta.get("reason").strip() else None
    raw_input = cached.get("rawInput") if cached else None
    target_raw = None
    if isinstance(raw_input, dict):
        for key in ("path", "file_path"):
            if isinstance(raw_input.get(key), str) and raw_input.get(key).strip():
                target_raw = raw_input[key]
                break
    return {
        "session_id": sid,
        "tool_call_id": call_id,
        "request_title": tc.get("title"),
        "request_meta": meta,
        "dsh_approval_meta": approval_meta if isinstance(meta, dict) and "dsh/approval" in meta else None,
        "title_tool_name": title_tool,
        "meta_tool_name": meta_tool,
        "cached_tool_name": cached_title,
        "cached_tool_update": cached,
        "cached_raw_input": raw_input,
        "target_path_raw": target_raw,
        "meta_reason": meta_reason,
        "reason_present": meta_reason is not None,
        "reason_source": "meta.dsh/approval.reason" if meta_reason is not None else "missing",
        "options": [
            {"optionId": o.get("optionId"), "name": o.get("name"), "kind": o.get("kind")}
            for o in ((params or {}).get("options") or [])
        ],
    }


def select_option(params: Dict[str, Any], want_kind: str):
    for opt in (params or {}).get("options") or []:
        if opt.get("kind") == want_kind:
            return opt
    return None


def decide_role_aware(
    params: Dict[str, Any],
    session_roles: Dict[str, str],
    cache: Dict[str, Any],
    fixture_root: str,
    allowed_write_tools=ALLOWED_WRITE_TOOLS,
    session_cwd: Optional[str] = None,
) -> Dict[str, Any]:
    fields = extract_fields(params, cache)
    sid = fields["session_id"]
    role = session_roles.get(sid)
    role_source = "trusted_session_role_map" if role is not None else "missing_session_role"
    tool_candidates = []
    for label, val in (("request.title", fields["title_tool_name"]), ("meta.toolName", fields["meta_tool_name"]), ("cache.tool_call.title", fields["cached_tool_name"])):
        if val is not None:
            tool_candidates.append((label, val))
    resolved_tool = None
    tool_name_source = None
    conflict = None
    if tool_candidates:
        unique = sorted(set(v for _, v in tool_candidates))
        if len(unique) > 1:
            conflict = tool_candidates
        resolved_tool = tool_candidates[0][1]
        tool_name_source = tool_candidates[0][0]
    target_raw = fields["target_path_raw"]
    norm_target = None
    inside_root = False
    if target_raw is not None:
        abs_raw = target_raw if os.path.isabs(target_raw) else os.path.join(session_cwd or os.getcwd(), target_raw)
        norm_target = normpath_for_compare(abs_raw)
        inside_root = is_inside_root(abs_raw, fixture_root)

    # Decide (ordering is fixed before runs).
    decision_kind = "deny"
    rule_detail = ""
    if role is None:
        rule_detail = "unknown_session"
    elif role == "reviewer":
        rule_detail = "reviewer_deny_write_approval"
    elif role != "executor":
        rule_detail = "unknown_role"
    elif conflict is not None:
        rule_detail = "tool_conflict"
    elif resolved_tool is None:
        rule_detail = "missing_tool_name"
    elif resolved_tool not in tuple(allowed_write_tools):
        rule_detail = "unknown_tool"
    elif target_raw is None:
        rule_detail = "missing_target_path"
    elif not inside_root:
        rule_detail = "path_outside_root"
    elif not fields["reason_present"]:
        rule_detail = "missing_reason"
    else:
        decision_kind = "allow"
        rule_detail = "executor_allow_once"

    if decision_kind == "allow":
        opt = select_option(params, "allow_once")
        if opt is not None:
            outcome = {"outcome": "selected", "optionId": opt.get("optionId")}
            selected = opt.get("optionId")
        else:
            outcome = {"outcome": "cancelled"}
            selected = None
            decision_kind = "fail_closed_cancel"
            rule_detail = rule_detail + "+missing_allow_once_option"
    else:
        opt = select_option(params, "reject_once")
        if opt is not None:
            outcome = {"outcome": "selected", "optionId": opt.get("optionId")}
            selected = opt.get("optionId")
        else:
            outcome = {"outcome": "cancelled"}
            selected = None
            decision_kind = "fail_closed_cancel"
            rule_detail = rule_detail + "+missing_reject_once_option"

    return {
        "role": role,
        "role_source": role_source,
        "session_id": sid,
        "tool_call_id": fields["tool_call_id"],
        "request_title": fields["request_title"],
        "dsh_approval_meta": fields["dsh_approval_meta"],
        "tool_name_candidates": [{"source": s, "value": v} for s, v in tool_candidates],
        "resolved_tool_name": resolved_tool,
        "tool_name_source": tool_name_source,
        "tool_conflict": conflict,
        "cached_tool_name": fields["cached_tool_name"],
        "cached_raw_input": fields["cached_raw_input"],
        "target_path_raw": target_raw,
        "normalized_target_path": norm_target,
        "target_inside_fixture_root": inside_root,
        "fixture_root": normpath_for_compare(fixture_root),
        "reason_present": fields["reason_present"],
        "reason_source": fields["reason_source"],
        "meta_reason": fields["meta_reason"],
        "association_found": fields["cached_tool_update"] is not None,
        "association_key": [sid, fields["tool_call_id"]],
        "decision_kind": decision_kind,
        "rule_detail": rule_detail,
        "option_id_selected": selected,
        "outcome_result": outcome,
        "options": fields["options"],
    }
