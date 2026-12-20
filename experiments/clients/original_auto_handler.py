"""Isolated copy of the upstream automatic permission decision.

Reference: external agent-cast `cast.py:1338-1346` (current working tree, unchanged):
    elif method == "session/request_permission":
        # Granted, whatever it is: what the member may do was said in the prompt.
        asked = params.get("toolCall") or {}
        opts = params.get("options") or []
        option = next((o for kind in ("allow_once", "allow_always") for o in opts if o.get("kind") == kind), None)
        log.write(f"[允许] {asked.get('kind', '')} {asked.get('title', '')}\n")
        log.flush()
        outcome = {"outcome": "selected", "optionId": option["optionId"]} if option else {"outcome": "cancelled"}
        send({"id": message["id"], "result": {"outcome": outcome}})

This module keeps the exact decision logic for E4 group A/B (original auto-approve client),
without touching the external repository. It intentionally ignores tool name, reason, role
and preceding updates.
"""


def decide_original_auto(params):
    asked = (params or {}).get("toolCall") or {}
    opts = (params or {}).get("options") or []
    option = next(
        (o for kind in ("allow_once", "allow_always") for o in opts if o.get("kind") == kind),
        None,
    )
    log_line = f"[允许] {asked.get('kind', '')} {asked.get('title', '')}\n"
    if option:
        outcome = {"outcome": "selected", "optionId": option["optionId"]}
        detail = "original_auto_allow_first_allow_option"
    else:
        outcome = {"outcome": "cancelled"}
        detail = "original_auto_no_allow_option_cancelled"
    return {
        "decision_kind": "allow" if option else "cancel",
        "rule_detail": detail,
        "option_id_selected": option.get("optionId") if option else None,
        "outcome_result": outcome,
        "log_line": log_line,
        "request_title_seen": asked.get("title"),
        "request_kind_seen": asked.get("kind"),
    }
