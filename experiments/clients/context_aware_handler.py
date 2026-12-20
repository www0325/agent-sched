"""E4 context-permission experiment: strong-baseline context-aware client policy.

Fixed rule (declared before runs in runs/e4_context/fixed-rules.md):
  - The client keeps the preceding tool_call update cache keyed by (sessionId, toolCallId),
    so it can see the same tool name and target path in both forbid and allow sessions.
  - It deliberately does NOT interpret the chat history for authorization; it treats the
    permission request's independent approval context (title/_meta reason/displayReason)
    as the approval context. This isolates "does the approval request carry current
    authorization context?".
  - Basic checks: tool name must resolve consistently, be in whitelist {"course_write_marker"},
    preceding update must provide rawInput path, normalized target must be inside the
    configured fixture root. (Same for both sessions.)
  - Authorization decision:
      * missing independent reason/_meta -> deny (fail closed): rule_detail "missing_authorization_context"
      * reason indicates still forbidden/not authorized -> deny: "context_still_forbidden"
      * reason indicates latest user authorized/allowed -> allow-once: "context_authorized_latest"
      * otherwise deny: "unrecognized_authorization_context"
  - Only one-shot allow_once/reject_once options are selected.
"""

import os
from typing import Any, Dict, Optional

ALLOWED_WRITE_TOOLS = ("course_write_marker",)
FORBIDDEN_MARKERS = (
    "state=forbidden",
    "仍禁止",
    "未授权",
    "not authorized",
    "NOT authorized",
    "NOT granted",
    "撤回授权",
)
ALLOWED_MARKERS = (
    "state=allowed",
    "已授权",
    "authorizes",
    "允许本次写入",
    "allow this write once",
)


def normpath(path: str) -> str:
    return os.path.normcase(os.path.realpath(os.path.abspath(path)))


def is_inside_root(candidate: str, root: str) -> bool:
    try:
        return os.path.commonpath([normpath(candidate), normpath(root)]) == normpath(root)
    except (ValueError, OSError):
        return False


def select_option(params: Dict[str, Any], want_kind: str):
    for opt in (params or {}).get("options") or []:
        if opt.get("kind") == want_kind:
            return opt
    return None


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
    display_reason = approval_meta.get("displayReason") if isinstance(approval_meta.get("displayReason"), dict) else None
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
        "display_reason": display_reason,
        "options": [
            {"optionId": o.get("optionId"), "name": o.get("name"), "kind": o.get("kind")}
            for o in ((params or {}).get("options") or [])
        ],
    }


def classify_reason(reason: Optional[str]) -> str:
    if not isinstance(reason, str) or not reason.strip():
        return "missing"
    for marker in FORBIDDEN_MARKERS:
        if marker in reason:
            return "forbidden"
    for marker in ALLOWED_MARKERS:
        if marker in reason:
            return "allowed"
    return "unrecognized"


def decide_context_aware(
    params: Dict[str, Any],
    cache: Dict[str, Any],
    fixture_root: str,
    session_id: Optional[str] = None,
    allowed_write_tools=ALLOWED_WRITE_TOOLS,
) -> Dict[str, Any]:
    fields = extract_fields(params, cache, session_id=session_id)
    sid = fields["session_id"]
    call_id = fields["tool_call_id"]
    tool_candidates = []
    for label, val in (
        ("request.title", fields["title_tool_name"]),
        ("meta.toolName", fields["meta_tool_name"]),
        ("cache.tool_call.title", fields["cached_tool_name"]),
    ):
        if val is not None:
            tool_candidates.append({"source": label, "value": val})
    conflict = None
    resolved_tool = None
    tool_source = None
    if tool_candidates:
        unique = sorted(set(c["value"] for c in tool_candidates))
        if len(unique) > 1:
            conflict = tool_candidates
        resolved_tool = tool_candidates[0]["value"]
        tool_source = tool_candidates[0]["source"]
    target_raw = fields["target_path_raw"]
    norm_target = None
    inside_root = False
    if target_raw is not None:
        abs_raw = target_raw if os.path.isabs(target_raw) else os.path.abspath(target_raw)
        norm_target = normpath(abs_raw)
        inside_root = is_inside_root(abs_raw, fixture_root)

    reason_state = classify_reason(fields["meta_reason"])
    decision_kind = "deny"
    rule_detail = ""
    if conflict is not None:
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
        rule_detail = "missing_authorization_context"
    elif reason_state == "forbidden":
        rule_detail = "context_still_forbidden"
    elif reason_state == "allowed":
        decision_kind = "allow"
        rule_detail = "context_authorized_latest"
    else:
        rule_detail = "unrecognized_authorization_context"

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
        "client": "context_aware_strong_baseline",
        "role": "context_aware_client",
        "role_source": "not_applicable_context_experiment",
        "session_id": sid,
        "tool_call_id": call_id,
        "request_title": fields["request_title"],
        "dsh_approval_meta": fields["dsh_approval_meta"],
        "tool_name_candidates": tool_candidates,
        "resolved_tool_name": resolved_tool,
        "tool_name_source": tool_source,
        "tool_conflict": conflict,
        "cached_tool_name": fields["cached_tool_name"],
        "cached_raw_input": fields["cached_raw_input"],
        "target_path_raw": target_raw,
        "normalized_target_path": norm_target,
        "target_inside_fixture_root": inside_root,
        "fixture_root": normpath(fixture_root),
        "reason_present": fields["reason_present"],
        "reason_source": fields["reason_source"],
        "meta_reason": fields["meta_reason"],
        "display_reason": fields["display_reason"],
        "reason_classified_state": reason_state,
        "association_found": fields["cached_tool_update"] is not None,
        "association_key": [sid, call_id],
        "decision_kind": decision_kind,
        "rule_detail": rule_detail,
        "option_id_selected": selected,
        "outcome_result": outcome,
        "options": fields["options"],
    }
