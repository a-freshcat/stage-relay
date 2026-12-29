"""Structured discussion order: pinned agenda, sequential roundtable turns,
stance/reply parsing, and moderator convergence handoff.
"""

from __future__ import annotations

import re
from datetime import datetime, timezone

STANCES = {
    "agree": "同意",
    "supplement": "补充",
    "disagree": "反对",
    "question": "提问",
}

_STANCE_ALIASES = {
    "同意": "agree", "赞同": "agree", "支持": "agree", "agree": "agree",
    "补充": "supplement", "建议": "supplement", "supplement": "supplement",
    "反对": "disagree", "不同意": "disagree", "异议": "disagree", "disagree": "disagree",
    "提问": "question", "疑问": "question", "询问": "question", "question": "question",
}

_FIRST_LINE_STANCE_RE = re.compile(
    r"^\s*(?:@[^\s]+\s+)*(?:[\[【\(]\s*(同意|赞同|支持|补充|建议|反对|不同意|异议|提问|疑问|询问|agree|supplement|disagree|question)\s*[\]】\)]|(同意|补充|反对|提问)\s*[:：])",
    re.IGNORECASE,
)


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def parse_stance(body, explicit, invalid_cls):
    if explicit is not None and explicit != "":
        if not isinstance(explicit, str) or explicit not in STANCES:
            raise invalid_cls("立场仅支持 agree / supplement / disagree / question。")
        return explicit
    if not isinstance(body, str):
        return None
    for line in body.splitlines():
        if not line.strip():
            continue
        match = _FIRST_LINE_STANCE_RE.match(line)
        if match:
            token = (match.group(1) or match.group(2) or "").strip().lower()
            return _STANCE_ALIASES.get(token)
        break
    return None


def clean_agenda(raw, valid_agents, actor, invalid_cls):
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise invalid_cls("议程格式必须是对象。")
    goal = raw.get("goal", "")
    if not isinstance(goal, str) or not goal.strip():
        return None
    goal = goal.strip()
    if len(goal) > 500:
        raise invalid_cls("议程目标不能超过 500 字。")
    done_when = raw.get("done_when", "")
    if done_when is None:
        done_when = ""
    if not isinstance(done_when, str) or len(done_when.strip()) > 300:
        raise invalid_cls("结束条件不能超过 300 字。")
    done_when = done_when.strip()
    ask_raw = raw.get("ask", [])
    if ask_raw is None:
        ask_raw = []
    if not isinstance(ask_raw, list) or any(not isinstance(x, str) for x in ask_raw):
        raise invalid_cls("需要回答的成员列表无效。")
    ask = [x for x in dict.fromkeys(ask_raw) if x in valid_agents]
    return {
        "goal": goal,
        "ask": ask,
        "done_when": done_when,
        "updated": _now(),
        "updated_by": actor,
    }


def clean_order(raw, valid_agents, prev, invalid_cls):
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise invalid_cls("讨论秩序配置必须是对象。")
    mode = raw.get("mode", (prev or {}).get("mode", "roundtable"))
    if mode not in {"roundtable", "parallel"}:
        raise invalid_cls("讨论模式仅支持 roundtable（圆桌轮流）或 parallel（并行）。")
    moderator = raw.get("moderator", (prev or {}).get("moderator", "planner"))
    if not isinstance(moderator, str) or (moderator not in {"planner", "user"} and moderator not in valid_agents):
        raise invalid_cls("主持人必须是方案监督、用户或项目成员。")
    max_rounds = raw.get("max_rounds", (prev or {}).get("max_rounds", 3))
    if not isinstance(max_rounds, int) or isinstance(max_rounds, bool) or not 1 <= max_rounds <= 10:
        raise invalid_cls("最大讨论轮次请填写 1-10 轮。")

    keep_runtime = isinstance(prev, dict) and prev.get("mode") == mode and mode == "roundtable"
    return {
        "mode": mode,
        "moderator": moderator,
        "max_rounds": max_rounds,
        "round": int(prev.get("round", 0)) if keep_runtime else 0,
        "current_speaker": prev.get("current_speaker") if keep_runtime else None,
        "queue": list(prev.get("queue") or []) if keep_runtime else [],
        "spoken": list(prev.get("spoken") or []) if keep_runtime else [],
        "awaiting_moderator": bool(prev.get("awaiting_moderator")) if keep_runtime else False,
        "trigger_message": prev.get("trigger_message") if keep_runtime else None,
    }


def resolve_moderator(project, order, thread_members):
    spec = (order or {}).get("moderator", "planner")
    if spec == "user":
        return "user"
    if spec == "planner":
        planner = (project.get("assignments") or {}).get("planner")
        if planner and planner in thread_members:
            return planner
        return thread_members[0] if thread_members else "user"
    if spec in thread_members:
        return spec
    return "user"


def advance_roundtable(project, order, actor, addressed, thread_members, agenda, message_id, invalid_cls, standby=None):
    """Advance one turn of a sequential roundtable discussion.

    Returns (audience, wake_recipients, wants_user_extra, roundtable_meta).
    Mutates `order` in place to persist the active round, queue, and spoken set.
    """
    members = list(dict.fromkeys(thread_members))
    standby_set = set(standby or ())
    active_members = [m for m in members if m not in standby_set]
    mod = resolve_moderator(project, order, members)
    active_mod = mod if mod not in standby_set else "user"
    others = [m for m in active_members if m != actor]
    max_rounds = int(order.get("max_rounds") or 3)

    if actor == "user":
        if addressed is not None:
            # Explicit @ from the user is allowed to wake even a standby member for this turn.
            targets = [m for m in addressed if m in members]
        elif active_mod != "user" and active_mod in active_members:
            # Unmentioned user message goes to active moderator first instead of waking everyone.
            targets = [active_mod]
        elif agenda and agenda.get("ask"):
            targets = [m for m in agenda["ask"] if m in active_members]
        else:
            targets = list(active_members)

        order["round"] = 1
        order["spoken"] = []
        order["awaiting_moderator"] = False
        order["trigger_message"] = message_id
        if not targets:
            order["current_speaker"] = None
            order["queue"] = []
            return [], [], False, None
        first, rest = targets[0], targets[1:]
        order["current_speaker"] = first
        order["queue"] = rest
        meta = {
            "round": 1,
            "max_rounds": max_rounds,
            "speaker": first,
            "queue": list(rest),
            "spoken": [],
            "moderator": mod,
            "step": "turn",
        }
        return targets, [first], False, meta

    # Agent turn inside roundtable mode.
    rnd = int(order.get("round") or 1)
    spoken = list(order.get("spoken") or [])
    queue = [m for m in (order.get("queue") or []) if m in active_members and m != actor]

    if order.get("awaiting_moderator") and actor != mod:
        raise invalid_cls("本轮圆桌发言已完成，请等待主持人提交收敛小结或由用户开启下一轮。")
    if actor in spoken and not (order.get("awaiting_moderator") and actor == mod):
        raise invalid_cls("本轮圆桌你已发言 1 次，请等待其他成员完成或由用户开启下一轮。")
    if rnd > max_rounds:
        raise invalid_cls(f"已达到最大讨论轮次（{max_rounds} 轮），请由主持人调用 relay_converge 提交小结或等待用户决定。")

    if actor not in spoken:
        spoken.append(actor)
    order["spoken"] = spoken
    order["current_speaker"] = None

    # 1) Remaining speakers in current round queue get the baton sequentially.
    if queue:
        nxt = queue.pop(0)
        order["queue"] = queue
        order["current_speaker"] = nxt
        order["awaiting_moderator"] = False
        audience = list(dict.fromkeys((addressed or []) + [nxt])) if addressed is not None else [nxt]
        meta = {
            "round": rnd,
            "max_rounds": max_rounds,
            "speaker": nxt,
            "queue": list(queue),
            "spoken": list(spoken),
            "moderator": mod,
            "step": "turn",
        }
        return audience, [nxt], False, meta

    order["queue"] = []

    # 2) Moderator delegating an unmentioned prompt or explicitly opening next round.
    if actor == mod and addressed:
        targets = [m for m in addressed if m in others]
        if targets:
            if spoken == [mod] and not order.get("awaiting_moderator"):
                # Moderator was first (e.g. received unmentioned user prompt) and delegates within round 1.
                first, rest = targets[0], targets[1:]
                order["current_speaker"] = first
                order["queue"] = rest
                order["awaiting_moderator"] = False
                meta = {
                    "round": rnd,
                    "max_rounds": max_rounds,
                    "speaker": first,
                    "queue": list(rest),
                    "spoken": list(spoken),
                    "moderator": mod,
                    "step": "turn",
                }
                return targets, [first], False, meta
            if rnd < max_rounds:
                next_rnd = rnd + 1
                first, rest = targets[0], targets[1:]
                order["round"] = next_rnd
                order["spoken"] = []
                order["current_speaker"] = first
                order["queue"] = rest
                order["awaiting_moderator"] = False
                meta = {
                    "round": next_rnd,
                    "max_rounds": max_rounds,
                    "speaker": first,
                    "queue": list(rest),
                    "spoken": [],
                    "moderator": mod,
                    "step": "turn",
                }
                return targets, [first], False, meta

    # 3) Round finished -> hand over to active moderator to converge, or notify user directly.
    order["awaiting_moderator"] = True
    if active_mod != "user" and active_mod in active_members and active_mod != actor:
        meta = {
            "round": rnd,
            "max_rounds": max_rounds,
            "moderator": active_mod,
            "spoken": list(spoken),
            "step": "converge",
            "expectation": "本轮所有发言已完成，请汇总要点与分歧，调用 relay_converge 提交讨论小结与 A/B 选项交由用户决定。",
        }
        return [active_mod], [active_mod], False, meta

    meta = {
        "round": rnd,
        "max_rounds": max_rounds,
        "moderator": active_mod,
        "spoken": list(spoken),
        "step": "awaiting_user",
    }
    return [], [], True, meta
