"""Compact wake briefs and compact inbox projections.

A wake must carry what the member needs to act *now*: the event that fired, the
object it references, and where to read the rest. The whole project — including
evidence of finished boards, resolved issues and archived chat — stays in the
database and is read on demand through `relay_project`, so nothing is lost.

Both projections are deliberately conservative: nothing is dropped that a member
needs in order to decide, and every shortened list is reported with its real
total so a member can tell a summary from the complete record. Wakes whose whole
purpose is evidence — `report` and `review` — deliver it unclipped.
"""

TASK_FIELDS = ("id", "title", "owner", "status", "dispatched", "archived")
ISSUE_FIELDS = ("id", "title", "status", "members", "task_ids", "archived", "created")
SHORT = 400
EXCERPT = 200
MERGE_LINES = 20
# A wake never claims to carry the whole evidence. Report/review get a longer
# preview because the reader is the one who must judge them, and the wake says
# exactly where the complete text is. Nothing is silently dropped: every cut
# string states its original length and the tool that returns it.
PREVIEW_KINDS = {"report", "review"}
PREVIEW = 1200
OPEN_TASK_LIMIT = 40
OPEN_ISSUE_LIMIT = 20


def _clip(value, limit=SHORT):
    if not isinstance(value, str):
        return value
    return value if len(value) <= limit else value[:limit] + f"…（原文 {len(value)} 字，用 relay_project 读取全文）"


def trimmed(detail, limit=SHORT):
    """Bound an event body without dropping which event it is.

    Ids, recipients, statuses and short text survive unchanged; only long prose
    is shortened, and it says so and names the tool that returns the rest.
    """
    if not isinstance(detail, dict):
        return detail
    out = {}
    for key, value in detail.items():
        if isinstance(value, str):
            out[key] = _clip(value, limit)
        elif isinstance(value, list):
            out[key] = value[:12] + ([f"…共 {len(value)} 项"] if len(value) > 12 else [])
        elif isinstance(value, dict):
            out[key] = trimmed(value, limit)
        else:
            out[key] = value
    return out


def counts(project):
    return {
        "tasks": len(project.get("tasks", [])),
        "open_tasks": len([t for t in project.get("tasks", []) if t.get("status") != "done"]),
        "issues": len(project.get("issues", [])),
        "open_issues": len([i for i in project.get("issues", []) if i.get("status") == "open"]),
        "chat": len(project.get("chat", [])),
    }


def project_summary(project):
    """The project as one screen: what is live, and how much history exists.

    Only work that can still change travels with a wake, and even that is capped
    so a project with hundreds of open boards cannot inflate every notification.
    Finished boards, resolved issues and archived chat are reported as counts —
    the member knows they exist and reads them through `relay_project` when a
    decision needs them. This is what keeps a wake the same size in year two as
    in week one.
    """
    tasks = [t for t in project.get("tasks", []) if not t.get("archived")]
    issues = [i for i in project.get("issues", []) if not i.get("archived")]
    live_tasks, done_tasks = [t for t in tasks if t.get("status") != "done"], [t for t in tasks if t.get("status") == "done"]
    open_issues, closed_issues = [i for i in issues if i.get("status") == "open"], [i for i in issues if i.get("status") != "open"]
    shown_tasks, hidden_tasks = live_tasks[:OPEN_TASK_LIMIT], max(0, len(live_tasks) - OPEN_TASK_LIMIT)
    shown_issues, hidden_issues = open_issues[:OPEN_ISSUE_LIMIT], max(0, len(open_issues) - OPEN_ISSUE_LIMIT)
    return {
        "id": project["id"],
        "title": project["title"],
        "goal": _clip(project.get("goal", "")),
        "demo": project.get("demo", False),
        "paused": project.get("paused", False),
        "closed": project.get("closed", False),
        "closed_at": project.get("closed_at"),
        "retention_days": project.get("retention_days"),
        "assignments": project.get("assignments", {}),
        **({"discussion": True, "discussion_members": project["discussion_members"]} if project.get("discussion") else {}),
        "workspace": project.get("workspace", ""),
        "summary_requested": project.get("summary_requested", False),
        "review_epoch": project.get("review_epoch", 0),
        "counts": counts(project),
        "tasks": [{k: t.get(k) for k in TASK_FIELDS} for t in shown_tasks],
        "issues": [{k: i.get(k) for k in ISSUE_FIELDS} for i in shown_issues],
        "omitted": {
            "done_tasks": len(done_tasks),
            "resolved_issues": len(closed_issues),
            "open_tasks_not_listed": hidden_tasks,
            "open_issues_not_listed": hidden_issues,
            "hint": "本摘要只含仍可能变化的工作且已截断；完整列表、证据与历史用 relay_project / relay_list 读取。",
        },
    }


def chat_tail(project, limit=5):
    chat = [m for m in project.get("chat", []) if not m.get("archived")]
    return [
        {"id": m["id"], "actor": m["actor"], "created": m.get("created"), "excerpt": _clip(m.get("body", ""), EXCERPT)}
        for m in chat[-limit:]
    ], len(chat)


def find(items, item_id):
    return next((x for x in items or [] if x.get("id") == item_id), None)


def task_view(task, preview=False):
    if not task:
        return None
    view = {k: task.get(k) for k in ("id", "title", "owner", "status", "acceptance", "dispatched", "archived", "before_block", "reviewed_by")}
    # A report or a review wake exists to bring evidence to whoever must judge
    # it, so it gets a longer preview — but never a claim of completeness: the
    # preview states its original length and the tool that returns all of it.
    limit = PREVIEW if preview else SHORT
    view["evidence"] = _clip(task.get("evidence", ""), limit)
    view["review"] = _clip(task.get("review", ""), limit)
    view["review_history"] = len(task.get("review_history", []) or [])
    if task.get("steps"):
        view["steps"] = [{"label": s.get("label", ""), "done": bool(s.get("done"))} for s in task["steps"][:12]]
    if task.get("progress"):
        prog = task["progress"]
        view["progress"] = {
            "phase": prog.get("phase", ""),
            "step": _clip(prog.get("step", ""), EXCERPT),
            "note": _clip(prog.get("note", ""), EXCERPT),
            "updated": prog.get("updated"),
        }
    if preview:
        view["full_evidence_via"] = "relay_task"
    return view


def issue_view(issue, message_id=None, roundtable=None):
    if not issue:
        return None
    messages = [m for m in issue.get("messages", []) if not m.get("archived")]
    focus = find(messages, message_id) if message_id else None
    if roundtable:
        # In sequential roundtable turns, let the next speaker see the latest
        # replies from this round (up to 4) without needing an extra tool call.
        tail_picks = messages[-4:]
        if focus and all(m["id"] != focus["id"] for m in tail_picks):
            picks = [focus, *tail_picks[-3:]]
        else:
            picks = tail_picks
    else:
        picks = [focus] if focus else messages[-1:]
    out = {
        "id": issue["id"], "title": issue["title"], "status": issue["status"],
        "members": issue["members"], "task_ids": issue.get("task_ids", []),
        "archived": issue.get("archived", False), "created": issue.get("created"),
        "choice": issue.get("choice"), "decision_note": _clip(issue.get("decision_note", "")),
        "options": [{"id": o["id"], "title": o["title"], "detail": _clip(o.get("detail", ""))} for o in issue.get("options", [])],
        "messages_total": len(messages),
        "focus_messages": [
            {"id": m["id"], "actor": m["actor"], "created": m.get("created"),
             "body": _clip(m.get("body", "")) if focus and m["id"] == focus["id"] else _clip(m.get("body", ""), EXCERPT),
             **({"stance": m["stance"]} if m.get("stance") else {}),
             **({"reply_to": m["reply_to"]} if m.get("reply_to") else {}),
             "attachments": [f.get("name") for f in m.get("attachments", [])],
             "decision": m.get("decision", False)}
            for m in picks
        ],
        "read_hint": "全部历史消息用 relay_project 的 issue_id 读取。",
    }
    if issue.get("agenda"):
        out["agenda"] = issue["agenda"]
    if issue.get("order"):
        o = issue["order"]
        out["order"] = {k: o.get(k) for k in ("mode", "moderator", "max_rounds", "round", "current_speaker", "queue", "spoken", "awaiting_moderator")}
    return out


def chat_view(project, message_id=None, roundtable=None):
    messages = [m for m in project.get("chat", []) if not m.get("archived")]
    focus = find(messages, message_id) if message_id else None
    if roundtable:
        tail_picks = messages[-4:]
        picks = [focus, *tail_picks[-3:]] if (focus and all(m["id"] != focus["id"] for m in tail_picks)) else tail_picks
    else:
        picks = [focus] if focus else messages[-1:]
    tail, total = chat_tail(project)
    out = {
        "messages_total": total,
        "focus_messages": [
            {"id": m["id"], "actor": m["actor"], "created": m.get("created"),
             "body": _clip(m.get("body", "")) if focus and m["id"] == focus["id"] else _clip(m.get("body", ""), EXCERPT),
             **({"stance": m["stance"]} if m.get("stance") else {}),
             **({"reply_to": m["reply_to"]} if m.get("reply_to") else {}),
             "attachments": [f.get("name") for f in m.get("attachments", [])]}
            for m in picks
        ],
        "recent": tail if not focus else [],
        "read_hint": "完整群聊用 relay_project 读取。",
    }
    if project.get("chat_agenda"):
        out["agenda"] = project["chat_agenda"]
    if project.get("chat_order"):
        o = project["chat_order"]
        out["order"] = {k: o.get(k) for k in ("mode", "moderator", "max_rounds", "round", "current_speaker", "queue", "spoken", "awaiting_moderator")}
    return out


def brief(project, agent, kind, actor, detail, seq=None):
    """One wake, bounded by the event rather than by the project's age."""
    preview = kind in PREVIEW_KINDS
    data = {
        "project": project_summary(project),
        "member": agent,
        "event": {
            "seq": seq, "kind": kind, "actor": actor,
            "detail": trimmed(detail, PREVIEW if preview else SHORT),
        },
    }
    workspace = project.get("discussion_workspaces", {}).get(agent)
    if workspace:
        data["project"]["workspace"] = workspace
    context = {}
    rt_info = detail.get("roundtable")
    issue_obj = find(project.get("issues", []), detail.get("issue_id"))
    agenda = (issue_obj.get("agenda") if issue_obj else None) or (
        project.get("chat_agenda") if kind in {"project_message", "record_archive", "record_restore", "converge_request"} else None
    )
    if agenda:
        context["agenda"] = agenda
    task = task_view(find(project.get("tasks", []), detail.get("task_id")), preview=preview)
    if task:
        context["task"] = task
    issue = issue_view(issue_obj, detail.get("message_id"), roundtable=rt_info or (kind == "converge_request"))
    if issue:
        context["issue"] = issue
    if kind in {"project_message", "record_archive", "record_restore", "converge_request"} and not detail.get("issue_id"):
        context["chat"] = chat_view(project, detail.get("message_id"), roundtable=rt_info or (kind == "converge_request"))
    if kind in {"summary_request", "summary_submit"} and project.get("summary"):
        context["summary"] = _clip(project["summary"].get("body", ""))
    if context:
        data["context"] = context
    if rt_info:
        data["roundtable"] = rt_info
    if kind in {"project_message", "message"}:
        focused = (context.get("chat") or issue or {}).get("focus_messages", [])
        message_id = detail.get("message_id")
        if any(m["id"] == message_id and m.get("attachments") for m in focused):
            args = {"project_id": project["id"], "message_id": message_id}
            if kind == "message":
                args["issue_id"] = detail["issue_id"]
            data["attachment_reader"] = {"tool": "relay_attachments", "arguments": args,
                                         "hint": "按工具返回的本机路径只读打开原件。"}
    reply = reply_target(project, agent, kind, detail, seq)
    if reply:
        data["reply"] = reply
    data["read_hint"] = "遇到事件之外的问题用 relay_project / relay_task / relay_issue / relay_message / relay_event / relay_list 按需读取全文。"
    return data


def reply_target(project, agent, kind, detail, seq):
    if kind == "converge_request":
        if agent not in (detail.get("wake_recipients") or detail.get("recipients") or []):
            return None
        extra_note = detail.get("note")
        exp = "用户请你起草讨论收敛小结与 2~4 个方案选项；调用 relay_converge 并带上 request_id 提交草稿供用户审改运行。"
        if extra_note:
            exp += f" 用户补充要求：{extra_note}"
        return {
            "tool": "relay_converge",
            "project_id": project.get("id"),
            **({"issue_id": detail.get("issue_id")} if detail.get("issue_id") else {}),
            "request_id": detail.get("request_id"),
            "expectation": exp,
        }
    if kind not in {"message", "project_message"}:
        return None
    rt = detail.get("roundtable")
    if rt and rt.get("step") == "converge" and rt.get("moderator") == agent:
        return {
            "tool": "relay_converge",
            "project_id": project.get("id"),
            **({"issue_id": detail.get("issue_id")} if detail.get("issue_id") else {}),
            "trigger_event": seq,
            "expectation": rt.get("expectation") or "本轮讨论已完成，请用 relay_converge 提交讨论小结与 A/B 选项交用户决定。",
        }
    addressed = detail.get("mentions") or detail.get("wake_recipients") or detail.get("recipients") or []
    explicit = agent in addressed or detail.get("mentions_user")
    if not explicit:
        return None
    if kind == "project_message":
        return {
            "tool": "relay_project_message",
            "project_id": project.get("id"),
            "trigger_event": seq,
            "trigger_message": detail.get("message_id"),
            "thread": "project",
            "expectation": "处理完后回到项目群聊回复（首行可带立场【同意/补充/反对/提问】并传 reply_to）；只确认收到也要回一句。",
        }
    return {
        "tool": "relay_send_message",
        "project_id": project.get("id"),
        "issue_id": detail.get("issue_id"),
        "trigger_event": seq,
        "trigger_message": detail.get("message_id"),
        "thread": "issue",
        "expectation": "处理完后回到这个议题回复（首行可带立场【同意/补充/反对/提问】并传 reply_to）；只确认收到也要回一句。",
    }
