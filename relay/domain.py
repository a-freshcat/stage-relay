"""Transactional workspace, decisions, and cooperative agent mailboxes.

No model calls and no desktop process control live here. An assignment is queued
until its assigned application explicitly acknowledges it through the bridge.
"""

from __future__ import annotations

import json
import mimetypes
import re
import secrets
import sqlite3
import stat
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from . import brief, discussion_order as dorder, rules


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def uid(prefix):
    return f"{prefix}_{secrets.token_hex(6)}"


# How a message can address the user themselves. The panel shows a red dot with a
# count for these, and clears it once the message has actually been looked at.
USER_LABELS = {"user", "我", "你", "群主", "用户"}
ISSUE_SCOPED_KINDS = frozenset({"message", "issue_create", "invite", "resolve"})


class Invalid(ValueError):
    pass


def text(value, label="内容", limit=10000):
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise Invalid(f"{label}不能为空，且不能超过 {limit} 字。")
    return value.strip()


def clean_steps(raw):
    if raw is None:
        return None
    if not isinstance(raw, list):
        raise Invalid("子步骤清单必须是列表。")
    items = []
    for item in raw:
        if not isinstance(item, str):
            raise Invalid("每条子步骤必须是文本。")
        label = item.strip()
        if not label:
            continue
        if len(label) > 120:
            raise Invalid("单条子步骤不能超过 120 字。")
        items.append(label)
    if len(items) > 12:
        raise Invalid("子步骤清单最多 12 项。")
    return items


def get(items, item_id, label):
    found = next((item for item in items if item["id"] == item_id), None)
    if found is None:
        raise Invalid(f"找不到{label}，请刷新后重试。")
    return found


def issue_dispatch_members(issue):
    """Members the user has asked to participate in this issue round."""
    request = next((m for m in reversed(issue["messages"])
                    if m["actor"] == "user" and not m.get("decision") and not m.get("archived")), None)
    if request is None:
        allowed = set()
    else:
        audience = request.get("audience")
        allowed = set(audience["ids"] if audience is not None else issue["members"])
    return (allowed | set(issue.get("wake_invites", []))) & set(issue["members"])


def initial_state():
    return {
        "version": 1,
        "agents": [
            {"id": "codex", "name": "Codex", "app": "codex", "last_seen": None, "session": ""},
            {"id": "deepseek", "name": "DeepSeek · DSH", "app": "dsh", "last_seen": None, "session": ""},
            {"id": "antigravity", "name": "Antigravity", "app": "antigravity", "last_seen": None, "session": ""},
        ],
        "projects": [],
    }


def make_project(title, goal, assignments, demo=False, workspace=""):
    return {
        "id": uid("project"), "title": title, "goal": goal, "demo": demo,
        "created": now(), "paused": False, "assignments": assignments, "workspace": workspace,
        "tasks": [], "issues": [], "chat": [], "summary": None, "summary_requested": False,
        "closed": False, "closed_at": None, "retention_days": None,
    }


def project_members(project):
    return (set(project["assignments"].values()) | set(project.get("discussion_members", []))
            | {t["owner"] for t in project["tasks"]}
            | {m for issue in project["issues"] for m in issue["members"]})


class Store:
    def __init__(self, path):
        self.path = Path(path)
        self.archive_dir = self.path.parent / "deleted-projects"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            db.execute("CREATE TABLE IF NOT EXISTS workspace (id INTEGER PRIMARY KEY CHECK(id=1), body TEXT NOT NULL)")
            db.execute("CREATE TABLE IF NOT EXISTS events (seq INTEGER PRIMARY KEY AUTOINCREMENT, project TEXT, kind TEXT NOT NULL, actor TEXT NOT NULL, body TEXT NOT NULL, created TEXT NOT NULL)")
            db.execute("INSERT OR IGNORE INTO workspace VALUES (1, ?)", (json.dumps(initial_state(), ensure_ascii=False),))

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.path, timeout=15)
        db.execute("PRAGMA busy_timeout=15000")
        try:
            yield db
            db.commit()
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    @staticmethod
    def _state(raw):
        """Load persisted state and add fields introduced by later versions.

        Older projects predate the project-level chat thread; reading must not
        rewrite their issues, decisions, or evidence.
        """
        state = json.loads(raw) if isinstance(raw, str) else raw
        for project in state.get("projects", []):
            project.setdefault("chat", [])
            # A project that has never had a stage summarised must still say so:
            # an absent key reads as "this version cannot do stages" rather than
            # "no stage exists yet".
            project.setdefault("stages", [])
            project.setdefault('review_epoch',0)
            # Unread user mentions are per project and per issue; the panel needs
            # to see "0" rather than "this build cannot track them".
            project.setdefault("user_mentions", [])
            # Follow-up reports are requested by hand, so the panel must be able to
            # show "还没有任何跟进汇报" instead of guessing from a missing key.
            project.setdefault("reports", [])
            project.setdefault("standby_members", [])
            project.setdefault("closed", False)
            project.setdefault("closed_at", None)
            project.setdefault("retention_days", None)
        return state

    def snapshot(self):
        with self.connect() as db:
            db.execute("BEGIN")
            state = self._state(db.execute("SELECT body FROM workspace WHERE id=1").fetchone()[0])
            rows = db.execute("SELECT seq, project, kind, actor, body, created FROM events ORDER BY seq DESC LIMIT 120").fetchall()
        state["events"] = [dict(seq=r[0], project=r[1], kind=r[2], actor=r[3], detail=json.loads(r[4]), created=r[5]) for r in rows]
        state["revision"] = rows[0][0] if rows else 0
        # Unread mentions per project and per issue, so a red dot can be drawn
        # without the panel guessing from message order.
        for project in state.get("projects", []):
            counts = {}
            for entry in project.get("user_mentions", []):
                key = entry.get("issue_id") or "project"
                counts[key] = counts.get(key, 0) + 1
            project["mention_counts"] = counts
            project["mention_total"] = sum(counts.values())
        return state

    @staticmethod
    def _event(db, project, kind, actor, detail):
        db.execute("INSERT INTO events(project,kind,actor,body,created) VALUES(?,?,?,?,?)", (project, kind, actor, json.dumps(detail, ensure_ascii=False), now()))

    def events_since(self, after=0, limit=100):
        with self.connect() as db:
            latest = db.execute("SELECT coalesce(max(seq), 0) FROM events").fetchone()[0]
            rows = db.execute(
                "SELECT seq, project, kind, actor, body, created FROM events WHERE seq > ? ORDER BY seq ASC LIMIT ?",
                (int(after), int(limit)),
            ).fetchall()
        items = [dict(seq=r[0], project=r[1], kind=r[2], actor=r[3], detail=json.loads(r[4]), created=r[5]) for r in rows]
        return latest, items

    def inbox(self, agent_id, after=None, full=False, ack=None):
        """Incremental read: no `after` means "continue from my acknowledged point".

        `full=true` re-reads the event log from the very beginning, page by page.
        It does not expand evidence: the projections stay summaries either way,
        and complete text comes from relay_project / relay_task / relay_issue /
        relay_message / relay_event / relay_list. The wording here says exactly
        that, because "full" that still returns clipped evidence would be a lie.

        The position never advances on its own. A member sees the same events
        until it says, in a later call, that it actually has them:
        `ack=<next_ack>`. That is the only proof the previous reply reached the
        caller — "the caller called again" is not, because a retry, a second
        bridge and a dropped response are indistinguishable. Until the ack
        arrives the events stay in the window, so a lost reply costs a
        duplicate, never a loss. `uncertain` deliveries are still never re-sent:
        reading is not executing.
        """
        if full:
            after = 0
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            state = self._state(db.execute("SELECT body FROM workspace WHERE id=1").fetchone()[0])
            agent = get(state["agents"], agent_id, "成员")
            agent["last_seen"] = now()
            revision = db.execute("SELECT COALESCE(MAX(seq),0) FROM events").fetchone()[0]
            confirmed = int(agent.get("inbox_acked") or 0)
            if ack is not None:
                if not isinstance(ack, int) or isinstance(ack, bool) or ack < 0:
                    raise Invalid("确认位置无效。")
                if ack > confirmed:
                    agent["inbox_acked"] = ack
                    confirmed = ack
                    db.execute("UPDATE workspace SET body=? WHERE id=1",
                               (json.dumps(state, ensure_ascii=False),))
            if after is not None:
                start = max(0, int(after))
            else:
                start = confirmed
            rows = db.execute("SELECT seq, project, kind, actor, body, created FROM events WHERE seq>? ORDER BY seq LIMIT 250", (start,)).fetchall()
        projects = [p for p in state["projects"] if not p["demo"] and agent_id in project_members(p)]
        project_ids = {p["id"] for p in projects}
        authorized_issues = {i["id"] for p in projects for i in p["issues"]
                             if not i.get("archived") and agent_id in issue_dispatch_members(i)}
        events = []
        for seq, project, kind, actor, body, created in rows:
            detail = json.loads(body)
            issue_id = detail.get("issue_id")
            if issue_id and kind in ISSUE_SCOPED_KINDS and issue_id not in authorized_issues:
                continue
            if project in project_ids and agent_id in detail.get("wake_recipients", detail.get("recipients", [])):
                events.append(dict(seq=seq, project=project, kind=kind, actor=actor, detail=brief.trimmed(detail), created=created))
        cursor = rows[-1][0] if rows else revision
        return {
            "agent_id": agent_id,
            # Summaries, not the whole record: the goal, the structure and the
            # state now, with evidence and full history one explicit read away.
            "projects": [brief.project_summary(p) for p in projects],
            "events": events,
            "cursor": cursor,
            "from_seq": start,
            "acked": confirmed,
            "next_ack": cursor,
            "ack_hint": "确认收到后再调用时传 ack=<next_ack>；不传则下次仍从同一位置开始。",
            "has_more": len(rows) == 250,
            "page": {"size": 250, "scanned": len(rows), "returned": len(events), "next_after": cursor,
                     "note": "游标是全局扫描位置，包含连接等记录。只查询 events 明列的 project 和 seq，禁止按游标范围猜测事件号。has_more 为真时用 after=<next_after> 翻页。"},
            "rules": {"version": rules.VERSION, "digest": rules.digest(agent_id), "tool": "relay_rules"},
            "read": {
                "project": "relay_project project_id=… 读取完整项目（含全部证据、群聊与议题历史）",
                "task": "relay_task project_id task_id",
                "issue": "relay_issue project_id issue_id",
                "message": "relay_message project_id message_id [issue_id] 读取单条消息原文",
                "list": "relay_list project_id kind=tasks|issues|chat|messages|events 分页读取完整条目，无需读整个项目",
                "event": "relay_event project_id seq",
                "rules": "relay_rules 规则原文",
                "history": "从头分页重读事件日志传 full=true 或 after=0；这两者只扩大事件范围，证据仍是摘要。",
                "complete": "完整证据与全文用 relay_project / relay_task / relay_issue / relay_message / relay_list 读取。"
            },
            "notice": "paused=true 时停止领取新工作；读取当前状态后再行动。事件不表示应用已执行。",
        }

    def readable(self, agent_id, project_id):
        """A member may read the full record of projects it belongs to."""
        with self.connect() as db:
            state = self._state(db.execute("SELECT body FROM workspace WHERE id=1").fetchone()[0])
        get(state["agents"], agent_id, "成员")
        project = get(state["projects"], project_id, "任务")
        mine = agent_id in project_members(project)
        if project["demo"] or not mine:
            raise Invalid("你不属于此任务，无法读取。")
        return project

    def read_project(self, agent_id, project_id):
        return self.readable(agent_id, project_id)

    def read_task(self, agent_id, project_id, task_id):
        return get(self.readable(agent_id, project_id)["tasks"], task_id, "工作板块")

    def read_issue(self, agent_id, project_id, issue_id):
        return get(self.readable(agent_id, project_id)["issues"], issue_id, "议题")

    def read_message(self, agent_id, project_id, message_id, issue_id=None):
        """One message, whole: the project thread or a named issue thread."""
        project = self.readable(agent_id, project_id)
        threads = []
        if issue_id:
            threads.append(get(project["issues"], issue_id, "议题")["messages"])
        else:
            threads.append(project.get("chat", []))
            threads.extend(issue["messages"] for issue in project["issues"])
        for thread in threads:
            found = next((m for m in thread if m["id"] == message_id), None)
            if found:
                return found
        raise Invalid("找不到这条消息，或它不属于该项目。")

    def read_attachments(self, agent_id, project_id, message_id, issue_id=None):
        """Resolve only files already attached to a message this member can access."""
        project = self.readable(agent_id, project_id)
        thread = project.get("chat", []) if issue_id is None else []
        message = next((m for m in thread if m["id"] == message_id and not m.get("archived")), None)
        if message is None:
            for issue in project["issues"]:
                if (issue_id is not None and issue_id != issue["id"]) or issue.get("archived") or agent_id not in issue["members"]:
                    continue
                message = next((m for m in issue["messages"] if m["id"] == message_id and not m.get("archived")), None)
                if message is not None:
                    break
        if message is None:
            raise Invalid("找不到可读取附件的消息，或当前成员无权访问。")

        data_dir = self.path.parent.resolve()
        root = data_dir / "uploads"
        files = []
        for attachment in message.get("attachments", []):
            file_id = attachment.get("id")
            if not isinstance(file_id, str) or not re.fullmatch(r"[0-9a-f]{24}", file_id):
                raise Invalid("消息中有无效的附件标识。")
            source = root / file_id
            manifest = root / f"{file_id}.json"
            try:
                if root.resolve(strict=True) != root:
                    raise Invalid("附件存放目录已重定向。")
                for path in (source, manifest):
                    info = path.lstat()
                    if not stat.S_ISREG(info.st_mode) or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                        raise Invalid("附件文件路径已重定向。")
                meta = json.loads(manifest.read_text(encoding="utf-8"))
                if (not isinstance(meta, dict) or meta.get("id") != file_id
                        or meta.get("project") not in {None, project_id}
                        or attachment.get("project") not in {None, project_id}):
                    raise Invalid("附件归属与消息不一致。")
                name = meta["name"]
                files.append({"id": file_id, "name": name, "size": source.stat().st_size,
                              "mime_type": mimetypes.guess_type(name)[0] or "application/octet-stream",
                              "local_path": str(source)})
            except (OSError, KeyError, TypeError, json.JSONDecodeError) as error:
                raise Invalid("附件原件或登记记录已不可用。") from error
        return {"message_id": message_id, "attachments": files}

    def read_list(self, agent_id, project_id, kind, offset=0, limit=50, issue_id=None):
        """Paged listing, so one entry never costs a whole project read.

        `kind` is one of tasks / issues / chat / messages / events. Everything is
        full text here; pagination is the only thing that bounds it, and the
        reply always states the total so a reader can tell a page from the whole.
        """
        project = self.readable(agent_id, project_id)
        if not isinstance(offset, int) or isinstance(offset, bool) or offset < 0:
            raise Invalid("分页起点无效。")
        if not isinstance(limit, int) or isinstance(limit, bool) or not 1 <= limit <= 200:
            raise Invalid("每页条数请填 1-200。")
        if kind == "tasks":
            items = project["tasks"]
        elif kind == "issues":
            items = project["issues"]
        elif kind == "chat":
            items = project.get("chat", [])
        elif kind == "messages":
            issue = get(project["issues"], issue_id, "议题")
            items = issue["messages"]
        elif kind == "events":
            with self.connect() as db:
                rows = db.execute("SELECT seq,kind,actor,body,created FROM events WHERE project=? ORDER BY seq",
                                  (project_id,)).fetchall()
            items = [dict(seq=r[0], kind=r[1], actor=r[2], detail=json.loads(r[3]), created=r[4]) for r in rows]
        else:
            raise Invalid("分页类型仅支持 tasks / issues / chat / messages / events。")
        page = items[offset:offset + limit]
        return {
            "project_id": project_id, "kind": kind,
            "total": len(items), "offset": offset, "returned": len(page),
            "next_offset": offset + len(page) if offset + len(page) < len(items) else None,
            "items": page,
            "note": "这是分页结果，不是全部；按 next_offset 继续读取，或直接用 relay_task / relay_issue / relay_message 取指定对象。",
        }

    def read_stages(self, agent_id, project_id, stage_id=None):
        """Every stage summary of one project, with its full body.

        The panel shows a few recent titles; a member that has to check what was
        persisted needs the whole history and the text, so this returns both and
        also names the resolved issues nobody has summarised yet — that is the
        work a supervisor still owes.
        """
        project = self.readable(agent_id, project_id)
        stages = list(project.get("stages", []))
        if stage_id:
            one = get(stages, stage_id, "阶段汇总")
            return one
        summarised = {s.get("issue_id") for s in stages if s.get("submitted")}
        pending = [{"id": i["id"], "title": i["title"], "task_ids": i.get("task_ids", []),
                    "resolved": i.get("resolved") or i.get("created")}
                   for i in project.get("issues", [])
                   if not i.get("archived") and i["status"] != "open" and i["id"] not in summarised]
        return {
            "project_id": project_id, "total": len(stages), "stages": stages,
            "final_summary": project.get("summary"),
            "pending_stages": pending,
            "note": ("stages 是全部阶段记录（含正文）；pending_stages 是已解决但还没有阶段汇总的议题。"
                     "提交阶段汇总用 relay_stage_summary，传 issue_id 即可当场建立，或传 stage_id 回答监督的请求。"),
        }

    def read_event(self, agent_id, project_id, seq):
        if not isinstance(seq, int) or isinstance(seq, bool) or seq < 1:
            raise Invalid("事件序号无效。")
        self.readable(agent_id, project_id)
        with self.connect() as db:
            row = db.execute("SELECT seq, project, kind, actor, body, created FROM events WHERE seq=?", (seq,)).fetchone()
        if not row or row[1] != project_id:
            raise Invalid("找不到这条事件，或它不属于该项目。")
        return dict(seq=row[0], project=row[1], kind=row[2], actor=row[3], detail=json.loads(row[4]), created=row[5])

    def apply(self, action, args, actor="user"):
        if not isinstance(args, dict):
            raise Invalid("请求参数必须是对象。")
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            state = self._state(db.execute("SELECT body FROM workspace WHERE id=1").fetchone()[0])
            if actor != "user":
                member = get(state["agents"], actor, "成员")
                member["last_seen"] = now()
            result = self._apply(db, state, action, args, actor)
            db.execute("UPDATE workspace SET body=? WHERE id=1", (json.dumps(state, ensure_ascii=False),))
        return result

    def _apply(self, db, state, action, a, actor, native_worker=False):
        # `summary_request` is deliberately not user-only: the progress supervisor
        # judges when a stage is done, and a summary nobody can ask for is a
        # summary nobody gets. The handler still checks the role and refuses when
        # the supervisor is itself the reporter.
        user_actions = {"project_create", "workspace_set", "demo_create", "demo_reset", "setup_record", "agent_save", "assign", "task_create", "task_edit", "dispatch", "pause", "resolve", "accept", "invite", "remove_member", "project_close", "record_archive", "record_restore", "project_forget", "project_restore", "report_request"}
        user_actions.update({"discussion_create", "discussion_confirm", "project_model_set", "parallel_configure", "stall_threshold_set", "thread_agenda_set", "thread_order_set", "standby_set", "converge_request", "issue_merge_archive"})
        if action in user_actions and actor != "user":
            raise Invalid("这项操作由用户决定。")
        if action == "setup_record":
            member = get(state["agents"], a.get("agent_id"), "成员")
            member["setup"] = {"configured": a["configured"], "path": a["path"], "created": now()}
            member["last_seen"] = None
            member["session"] = ""
            self._event(db, None, action, actor, {"name": member["name"], "text": "已配置接入，等待应用确认" if a["configured"] else "用户撤销了应用接入"})
            return member["setup"]
        if action == "agent_save":
            agent_id = a.get("id")
            app = a.get("app")
            if app not in {"codex", "dsh", "antigravity"}:
                raise Invalid("请选择支持的应用。")
            name = text(a.get("name"), "成员名称", 60)
            if agent_id:
                member = get(state["agents"], agent_id, "成员")
                if member["app"] != app:
                    raise Invalid("已有成员不能改绑应用，请新建成员。")
                member["name"] = name
            else:
                member = {"id": uid(app), "name": name, "app": app, "last_seen": None, "session": ""}
                state["agents"].append(member)
            self._event(db, None, action, actor, {"name": name})
            return member
        if action == "connect":
            if actor == "user":
                raise Invalid("接入需要成员身份。")
            member = get(state["agents"], actor, "成员")
            member["session"] = text(a.get("session", "MCP session"), "会话", 200)
            self._event(db, None, action, actor, {"name": member["name"]})
            return {"agent": member, "notice": "这是协作信箱。请主动读取 relay_inbox；本接口不会自行唤醒已结束的应用会话。"}
        if action == "discussion_create":
            ids = a.get("members")
            if not isinstance(ids, list) or not ids or any(not isinstance(m, str) for m in ids):
                raise Invalid("至少选择一位讨论成员。")
            ids = list(dict.fromkeys(ids))
            for member_id in ids:
                get(state["agents"], member_id, "讨论成员")
            goal = text(a.get("goal"), "需求或案例", 6000)
            title = text(a.get("title") or goal.splitlines()[0][:60], "讨论名称", 100)
            p = make_project(title, goal, {})
            p.update(discussion=True, discussion_members=ids,
                     models=self._models(state, ids, a.get("models", {})))
            antigravity_session = a.get("antigravity_session")
            if antigravity_session:
                if ("antigravity" not in ids or not isinstance(antigravity_session, str)
                        or a.get("workspace")):
                    raise Invalid("选择 Antigravity 会话时，请勾选该成员并沿用会话的工作区。")
                from .runtime import Runtime
                if not db.execute("SELECT 1 FROM sqlite_master WHERE name='native_hosts'").fetchone():
                    raise Invalid("Antigravity 原生连接尚未就绪。")
                Runtime.bind_discussion_antigravity(db, p, antigravity_session)
            elif a.get("workspace"):
                p["workspace"] = self._workspace(a["workspace"])
            else:
                workspace = self.path.parent / "discussions" / p["id"]
                workspace.mkdir(parents=True)
                p["workspace"] = str(workspace.resolve())
            state["projects"].append(p)
            self._apply(db, state, "project_message",
                        {"project_id": p["id"], "body": goal, "mentions": ids}, actor)
            return p
        if action in {"project_create", "demo_create"}:
            assignments = a.get("assignments", {"planner": "codex", "executor": "deepseek", "reporter": "antigravity" if action=='demo_create' else "codex"})
            self._assignments(state, assignments)
            title = text(a.get("title", "任务管理面板"), "任务名称", 100)
            goal = text(a.get("goal", "完成一个任务管理面板，明确记录方案、执行结果与交付依据。"), "目标", 6000)
            models = self._models(state, assignments.values(), a.get("models", {}))
            workspace = self._workspace(a.get("workspace"), a.get("create_workspace") is True) if action == "project_create" else ""
            p = make_project(title, goal, assignments, action == "demo_create", workspace)
            if models:
                p["models"] = models
            valid_agents = {ag["id"] for ag in state["agents"]}
            if a.get("order") is not None:
                p["chat_order"] = dorder.clean_order(a.get("order"), valid_agents, None, Invalid)
            if a.get("agenda") is not None:
                p["chat_agenda"] = dorder.clean_agenda(a.get("agenda"), valid_agents, actor, Invalid)
            state["projects"].append(p)
            if p["demo"]:
                self._demo(p)
            self._event(db, p["id"], action, actor, {"text": f"创建{'演示' if p['demo'] else ''}任务：{p['title']}"})
            return p
        if action == "project_restore":
            # Recycling is reversible: the whole project is read back from its
            # recovery file, so history, chat and evidence all return intact.
            project_id = a.get("project_id")
            source = self.archive_dir / f"project-{project_id}.json" if isinstance(project_id, str) else None
            if not source or not source.is_file():
                raise Invalid("找不到这条项目记录的可恢复文件。")
            if any(x["id"] == project_id for x in state["projects"]):
                raise Invalid("这条项目记录已经在列表中。")
            project = self._state({"projects": [json.loads(source.read_text(encoding="utf-8"))]})["projects"][0]
            state["projects"].append(project)
            self._event(db, project_id, action, actor, {"text": f"用户把项目记录移回列表：{project['title']}", "project": project_id, "recipients": sorted(set(project["assignments"].values()))})
            return {"restored": project_id, "title": project["title"]}
        p = get(state["projects"], a.get("project_id"), "任务")
        members = project_members(p)
        if action=='review':members.update(p.get('reviewer_history',[]))
        if actor != "user" and (p["demo"] or actor not in members):
            raise Invalid("你不属于此任务，或此任务仅为演示。")
        if action == "project_forget":
            # Deleting a project removes the record from the active list only.
            # The whole project (chat, issues, decisions, evidence) is written to
            # a recovery file first, and the workspace itself is never touched.
            if p.get("demo"):
                raise Invalid("演示任务不能删除；重置即可。")
            if len(state["projects"]) <= 1:
                raise Invalid("这是最后一条项目记录，不能全部删除。")
            if not p.get("closed"):
                raise Invalid("请先结束任务，再删除项目记录。")
            self.archive_dir.mkdir(parents=True, exist_ok=True)
            target = self.archive_dir / f"project-{p['id']}.json"
            target.write_text(json.dumps(p, ensure_ascii=False, indent=2), encoding="utf-8")
            state["projects"] = [x for x in state["projects"] if x["id"] != p["id"]]
            self._event(db, None, action, actor, {"text": f"用户删除了项目记录：{p['title']}（全文已写入可恢复文件，工作区未动）", "project": p["id"], "recover": str(target), "recipients": list(members)})
            return {"deleted": p["id"], "recover": str(target)}
        if p.get("closed") and action not in {"project_close", "record_archive", "record_restore"}:
            # A closed project keeps its history readable and exportable, but no
            # action may add work, revoke decisions, or wake members again.
            raise Invalid("任务已结束：只能查看与导出，不能再派发、汇报或改动。")
        if p.get("discussion"):
            if action == "discussion_confirm":
                return self._confirm_discussion(db, state, p, a, actor)
            if action not in {"project_message", "project_model_set", "record_archive", "record_restore", "pause", "project_close"}:
                raise Invalid("请先确认讨论方案并完成项目分工。")
        elif action == "discussion_confirm":
            raise Invalid("该讨论已转为正式项目。")
        recipients = list(members)
        detail = {"recipients": recipients}
        result = p
        if action == "project_model_set":
            member_id = a.get("agent_id")
            if not isinstance(member_id, str) or member_id not in members:
                raise Invalid("请选择此项目的成员。")
            models = p.setdefault("models", {})
            if a.get("selection") is None:
                models.pop(member_id, None)
            else:
                models.update(self._models(state, members, {member_id: a["selection"]}))
            detail.update(text="用户更新了项目会话模型", recipients=[])
        elif action in {"record_archive", "record_restore"}:
            kind = a.get("kind")
            if kind not in {"project_message", "issue_message", "issue", "task"}:
                raise Invalid("请选择群聊消息、议题消息、议题或工作板块。")
            item_id = a.get("item_id")
            if kind == "project_message":
                item = get(p["chat"], item_id, "群聊消息")
            elif kind == "issue_message":
                issue = get(p["issues"], a.get("issue_id"), "议题")
                item = get(issue["messages"], item_id, "议题消息")
            elif kind == "issue":
                item = get(p["issues"], item_id, "议题")
            else:
                item = get(p["tasks"], item_id, "工作板块")
            archived = action == "record_archive"
            if bool(item.get("archived")) == archived:
                raise Invalid("记录已经处于所选状态，请刷新。")
            if kind == "task":
                if archived and item["status"] not in {"todo", "queued", "cancelled", "done"}:
                    raise Invalid("进行中或待核验板块先处理工作与核验，再回收记录。其待送达事件会同时撤销。")
                if archived and any(not i.get("archived") and i["status"] == "open" and item_id in i["task_ids"] for i in p["issues"]):
                    raise Invalid("板块关联未决议题，请先解决或回收议题。")
            if kind == "issue" and not archived:
                if any(get(p["tasks"], tid, "关联板块").get("archived") for tid in item["task_ids"]):
                    raise Invalid("请先恢复此议题关联的工作板块。")
            if kind == "issue_message" and not archived and issue.get("archived"):
                raise Invalid("请先恢复所属议题。")
            item["archived"] = archived
            item["archived_at"] = now() if archived else None
            if kind == "issue" and item["status"] == "open":
                for task in p["tasks"]:
                    if task["id"] not in item["task_ids"]:
                        continue
                    others = any(i is not item and i["status"] == "open" and not i.get("archived") and task["id"] in i["task_ids"] for i in p["issues"])
                    if archived and task["status"] == "blocked" and not others:
                        task["status"] = task.pop("before_block", "queued" if task["dispatched"] else "todo")
                    elif not archived and not others and task["status"] != "blocked":
                        task["before_block"] = task["status"]
                        task["status"] = "blocked"
            p["summary_requested"] = False
            detail.update(text=f"用户{'回收' if archived else '恢复'}了{kind}记录", kind=kind, item_id=item_id,
                          issue_id=a.get("issue_id") if kind == "issue_message" else item_id if kind == "issue" else None,
                          archived=archived, recipients=[])
            result = item
        elif action == "workspace_set":
            if p.get("workspace"):
                raise Invalid("任务已绑定工作区。更换目录请新建任务，避免混用已有交付依据。")
            if any(t["dispatched"] for t in p["tasks"]) and not p["paused"]:
                raise Invalid("请先暂停任务，再补充工作区。")
            p["workspace"] = self._workspace(a.get("workspace"), a.get("create_workspace") is True)
            detail.update(text="用户指定了工作区：" + p["workspace"])
        elif action == "demo_reset":
            if not p["demo"]:
                raise Invalid("只能重置演示任务。")
            p.update(paused=False, summary=None, summary_requested=False, closed=False)
            p["assignments"] = {"planner": "codex", "executor": "deepseek", "reporter": "antigravity"}
            self._demo(p)
            detail.update(text="已恢复演示任务的初始场景")
        elif action == "assign":
            self._assignments(state, a.get("assignments"))
            new_executor = a["assignments"]["executor"]
            if p.get("parallel_execution", {}).get("enabled") and new_executor != p["assignments"]["executor"]:
                if any(t.get("parallel_execution") and not t.get("archived")
                       and t["status"] in {"queued", "running", "blocked"} for t in p["tasks"]):
                    raise Invalid("请先完成或回收已有并行板块，再调整执行岗位。")
                if get(state["agents"], new_executor, "执行成员")["app"] not in {"codex", "dsh"}:
                    p["parallel_execution"]["enabled"] = False
            previous=p['assignments']['planner']
            if previous!=a['assignments']['planner']:
                p['review_epoch']=p.get('review_epoch',0)+1
                p['reviewer_history']=list(set(p.get('reviewer_history',[])) | {previous})
            p["assignments"] = a["assignments"]
            p["summary_requested"] = False
            detail.update(text="用户调整了职责分工", recipients=list(set(recipients) | set(a["assignments"].values())))
        elif action == "task_create":
            get(state["agents"], a.get("owner"), "负责人")
            step_labels = clean_steps(a.get("steps"))
            task = {"id": uid("task"), "title": text(a.get("title"), "板块名称", 150), "acceptance": text(a.get("acceptance"), "验收条件", 3000), "owner": a["owner"], "status": "todo", "evidence": "", "review": "", "dispatched": False}
            if step_labels:
                task["steps"] = [{"label": label, "done": False} for label in step_labels]
            p["tasks"].append(task)
            p["summary_requested"] = False
            p["summary"] = None
            detail.update(text=f"新增板块：{task['title']}", recipients=[task["owner"]])
            result = task
        elif action == "task_edit":
            t = get(p["tasks"], a.get("task_id"), "工作板块")
            if t["dispatched"]:
                raise Invalid("已派发的板块不能改写分工，请新增板块交接。")
            get(state["agents"], a.get("owner"), "负责人")
            t.update(title=text(a.get("title"), "板块名称", 150), acceptance=text(a.get("acceptance"), "验收条件", 3000), owner=a["owner"])
            if "steps" in a:
                step_labels = clean_steps(a.get("steps"))
                if step_labels:
                    t["steps"] = [{"label": label, "done": False} for label in step_labels]
                else:
                    t.pop("steps", None)
            result = t
            detail.update(text=f"更新板块：{t['title']}")
        elif action == "stall_threshold_set":
            minutes = a.get("minutes")
            if not isinstance(minutes, int) or isinstance(minutes, bool) or not 0 <= minutes <= 240:
                raise Invalid("停滞提示阈值请填写 0-240 分钟（0 表示关闭）。")
            p["stall_minutes"] = minutes
            detail.update(text=f"停滞提示阈值设为 {minutes} 分钟" if minutes else "已关闭停滞提示", minutes=minutes, recipients=[])
            result = {"stall_minutes": minutes}
        elif action == "parallel_configure":
            from . import parallel
            result = parallel.configure(db, state, p, a)
            detail.update(text="已更新执行岗位的并行设置", recipients=[])
        elif action == "dispatch":
            if p["paused"]:
                raise Invalid("任务处于暂停派发状态。")
            if p.get("closed"):
                raise Invalid("任务已结束，不能再派发新工作。")
            if p["demo"]:
                raise Invalid("演示任务不会向真实应用派发，请先新建任务。")
            if not p.get("workspace") or not Path(p["workspace"]).is_dir():
                raise Invalid("请先指定一个可用的本地文件夹作为工作区。")
            pending = [t for t in p["tasks"] if not t["dispatched"] and not t.get("archived")]
            chosen = a.get("task_ids")
            if chosen is not None:
                if (not isinstance(chosen, list) or any(not isinstance(item, str) for item in chosen)
                        or set(chosen) - {t["id"] for t in pending}):
                    raise Invalid("请重新选择仍待派发的工作板块。")
                pending = [t for t in pending if t["id"] in chosen]
            if not pending:
                raise Invalid("没有待派发的板块，请先添加。")
            if p.get("parallel_execution", {}).get("enabled"):
                from . import parallel
                parallel.register(db, p, pending)
            for t in pending:
                t["dispatched"] = True
                t["status"] = "queued"
                self._event(db, p["id"], "task_queued", actor, {"text": f"等待应用领取：{t['title']}", "task_id": t["id"], "recipients": [t["owner"], p["assignments"]["planner"]]})
            detail.update(text=f"已加入信箱：{len(pending)} 个板块；等待应用领取")
        elif action == "pause":
            if not isinstance(a.get("paused"), bool):
                raise Invalid("暂停状态无效。")
            p["paused"] = a["paused"]
            detail.update(paused=p['paused'], text="已暂停派发；向成员发送协作暂停通知" if p["paused"] else "已恢复派发；向成员发送继续通知")
        elif action == "project_close":
            # "Summary submitted" and "user ends the project" are separate stages:
            # closing stops dispatch and revokes pending work first, then the
            # runtime archives panel-created sessions and only unbinds user-bound
            # ones. History stays readable and exportable.
            if p.get("closed"):
                raise Invalid("任务已经结束，无需重复结束。")
            days = a.get("retention_days", 7)
            if not isinstance(days, int) or isinstance(days, bool) or not 1 <= days <= 365:
                raise Invalid("保留期请填写 1-365 天。")
            p.update(closed=True, closed_at=now(), paused=True, summary_requested=False, retention_days=days)
            cancelled = []
            for t in p["tasks"]:
                if t["status"] != "done":
                    t["status"] = "cancelled"
                    cancelled.append(t["title"])
            detail.update(
                text="用户结束了任务" + (f"，撤销 {len(cancelled)} 个未完成板块" if cancelled else "，所有板块已验收"),
                cancelled=cancelled, retention_days=days,
            )
            result = p
        elif action == "progress":
            t = get(p["tasks"], a.get("task_id"), "工作板块")
            if actor != t["owner"]:
                raise Invalid("只能上报自己负责的板块进展。")
            if t.get("archived"):
                raise Invalid("此工作板块已回收。")
            if p.get("closed"):
                raise Invalid("任务已结束，不能再上报进展。")
            if p["paused"]:
                raise Invalid("用户已暂停，请停止推进。")
            if not t["dispatched"]:
                raise Invalid("用户尚未派发此板块。")
            if t["status"] in {"done", "cancelled"}:
                raise Invalid("板块已结束或已验收，不能再更新进展。")
            if t["status"] == "review":
                raise Invalid("板块已提交核验，如需返修请等待监督者交回。")
            raw_phase = a.get("phase")
            step = a.get("step", "")
            note = a.get("note", "")
            if step is None:
                step = ""
            if note is None:
                note = ""
            if not isinstance(step, str) or len(step.strip()) > 120:
                raise Invalid("当前步骤名称不能超过 120 字。")
            if not isinstance(note, str) or len(note.strip()) > 1000:
                raise Invalid("进展说明不能超过 1000 字。")
            step, note = step.strip(), note.strip()
            new_steps = clean_steps(a.get("steps")) if "steps" in a else None
            done_steps = clean_steps(a.get("done_steps")) if "done_steps" in a else None
            step_done = a.get("step_done")
            if step_done is not None and not isinstance(step_done, bool):
                raise Invalid("step_done 必须是布尔值。")
            if raw_phase is None:
                phase = "started" if (t["status"] == "queued" and not step and not note and not done_steps) else "step"
            elif raw_phase in {"started", "step", "blocked", "done"}:
                phase = raw_phase
            else:
                raise Invalid("phase 仅支持 started / step / blocked / done。")
            if raw_phase is None and not any([step, note, new_steps, done_steps]):
                raise Invalid("请至少提供 phase、step、note 或 steps 之一。")
            if t["status"] == "blocked" and phase != "blocked":
                raise Invalid("该板块有未解决议题，请先协商。")
            if t["status"] == "queued" and phase != "blocked":
                t["status"] = "running"
            if new_steps is not None:
                prev_done = {item["label"]: bool(item.get("done")) for item in (t.get("steps") or [])}
                if new_steps:
                    t["steps"] = [{"label": label, "done": prev_done.get(label, False)} for label in new_steps]
                else:
                    t.pop("steps", None)
            if t.get("steps"):
                done_set = set(done_steps or [])
                if step_done is True and step:
                    done_set.add(step)
                if done_set:
                    for item in t["steps"]:
                        if item["label"] in done_set:
                            item["done"] = True
            ts = now()
            entry = {"phase": phase, "step": step, "note": note, "updated": ts, "actor": actor}
            history = list((t.get("progress") or {}).get("history") or [])
            history.append(entry)
            t["progress"] = {**entry, "history": history[-10:]}
            phase_labels = {"started": "开工", "step": "进展", "blocked": "受阻", "done": "准备提审"}
            parts = [f"{phase_labels[phase]}：{t['title']}"]
            if step:
                parts.append(step)
            if note:
                parts.append(note[:160])
            detail.update(text=" · ".join(parts), task_id=t["id"], phase=phase, step=step, note=note, recipients=[])
            result = {
                "task_id": t["id"],
                "status": t["status"],
                "progress": entry,
                "steps": t.get("steps", []),
            }
        elif action == "report":
            t = get(p["tasks"], a.get("task_id"), "工作板块")
            if t.get("parallel_execution") and not native_worker:
                raise Invalid("并行板块由已绑定的原生工作会话提交核验。")
            if actor != t["owner"]:
                raise Invalid("只能汇报自己负责的板块。")
            if t.get("archived"):
                raise Invalid("此工作板块已回收。")
            if p["paused"]:
                raise Invalid("用户已暂停，请停止推进。仍可发送议题消息。")
            if not t["dispatched"]:
                raise Invalid("用户尚未派发此板块。")
            if t["status"] == "done":
                raise Invalid("板块已经验收，不能覆盖结果。")
            status = a.get("status")
            if status not in {"running", "review"}:
                raise Invalid("状态仅支持 running 或 review；完成后交给监督者验收。")
            if any(t["id"] in i["task_ids"] and i["status"] == "open" and not i.get("archived") for i in p["issues"]):
                raise Invalid("该板块有未解决议题，请先协商。")
            evidence = text(a.get("evidence"), "进展与检查依据", 10000)
            t.update(status=status, evidence=evidence)
            detail.update(text=f"成员汇报：{t['title']}", task_id=t["id"], status=status, evidence=evidence, recipients=[p["assignments"]["planner"]])
            result = t
        elif action in {"accept", "review"}:
            t = get(p["tasks"], a.get("task_id"), "工作板块")
            if action=='review':
                if actor!=p['assignments']['planner'] and actor not in p.get('reviewer_history',[]):
                    raise Invalid('只有方案监督负责人可以核验。')
                epoch=a.get('review_epoch')
                if epoch is not None and (not isinstance(epoch,int) or isinstance(epoch,bool) or epoch<0):
                    raise Invalid('审核轮次无效。')
                if actor!=p['assignments']['planner'] or (epoch is not None and epoch!=p.get('review_epoch',0)):
                    reference={'actor':actor,'evidence':text(a.get('evidence'),'核验依据',10000),'created':now(),'reason':'审核负责人或轮次已变更，仅供参考'}
                    t.setdefault('review_history',[]).append(reference)
                    self._event(db,p['id'],'review_reference',actor,{'text':'旧审核结果已保留为参考，未改变当前验收状态','task_id':t['id']})
                    return {'reference_only':True,'task_id':t['id']}
                if p.get('review_epoch',0)>0 and epoch is None:
                    raise Invalid('审核负责人已变更，请先读取最新项目并携带 review_epoch 提交本轮核验。')
            if t.get("archived"):
                raise Invalid("此工作板块已回收。")
            if t["status"] != "review":
                raise Invalid("仅可核验已提交检查依据的板块。")
            if action == "review" and actor == t["owner"]:
                raise Invalid("不能核验自己执行的板块，请交给用户核验。")
            evidence = text(a.get("evidence"), "核验依据", 10000)
            approved = a.get("approved")
            if not isinstance(approved, bool):
                raise Invalid("请选择通过或返修。")
            t.update(status="done" if approved else "queued", review=evidence, reviewed_by=actor)
            p["summary_requested"] = False
            detail.update(text=f"{'验收通过' if approved else '交回返修'}：{t['title']}", task_id=t["id"],
                          evidence=evidence, recipients=[t["owner"], p["assignments"]["reporter"]])
            result = t
        elif action == "issue_create":
            p["summary_requested"] = False
            p["summary"] = None
            task_ids = a.get("task_ids", [])
            if not isinstance(task_ids, list):
                raise Invalid("关联板块无效。")
            for task_id in task_ids:
                t = get(p["tasks"], task_id, "关联板块")
                if t.get("archived"):
                    raise Invalid("关联板块已回收，请先恢复。")
                if t["status"] == "done":
                    raise Invalid("已验收板块不能被阻塞，请新增后续板块。")
            requested_members = a.get("members", list(p["assignments"].values()))
            if not isinstance(requested_members, list):
                raise Invalid("议题成员无效。")
            for member_id in requested_members:
                get(state["agents"], member_id, "议题成员")
            issue_members = list(dict.fromkeys(requested_members + [p["assignments"]["planner"]]
                                               + ([actor] if actor != "user" else [])))
            options = a.get("options", [])
            if not isinstance(options, list) or len(options) > 4:
                raise Invalid("选项最多 4 项。")
            clean_options = [{"id": uid("option"), "title": text(o.get("title"), "选项", 150), "detail": text(o.get("detail"), "影响说明", 2000)} for o in options]
            if len(clean_options) == 1:
                raise Invalid("请提供至少两个选项，或只创建讨论。")
            body = text(a.get("body"), "问题说明", 10000)
            valid_agents = {ag["id"] for ag in state["agents"]}
            issue = {"id": uid("issue"), "title": text(a.get("title"), "议题名称", 150), "creator": actor, "members": issue_members, "task_ids": list(dict.fromkeys(task_ids)), "status": "open", "options": clean_options, "choice": None, "decision_note": "", "messages": [{"id": uid("message"), "actor": actor, "body": body, "created": now(), "attachments": []}], "created": now()}
            if a.get("agenda") is not None:
                agenda = dorder.clean_agenda(a.get("agenda"), valid_agents, actor, Invalid)
                if agenda:
                    issue["agenda"] = agenda
            if a.get("order") is not None:
                order_cfg = dorder.clean_order(a.get("order"), valid_agents, None, Invalid)
                if order_cfg:
                    issue["order"] = order_cfg
            recipients = []
            wake_recipients = None
            standby_set = set(p.get("standby_members") or [])
            if actor == "user":
                addressed, _ = self._mentions(state, body, issue_members, a.get("mentions"))
                if issue.get("order", {}).get("mode") == "roundtable":
                    recipients, wake_recipients, _, rt_meta = dorder.advance_roundtable(
                        p, issue["order"], actor, addressed, issue_members, issue.get("agenda"), issue["messages"][0]["id"], Invalid, standby=standby_set
                    )
                    if rt_meta:
                        detail["roundtable"] = rt_meta
                else:
                    if addressed is None:
                        recipients = [m for m in dict.fromkeys(requested_members) if m not in standby_set]
                    else:
                        recipients = addressed
                        override = [m for m in recipients if m in standby_set]
                        if override:
                            detail["standby_override"] = override
                if wake_recipients is not None and addressed is not None:
                    override = [m for m in wake_recipients if m in standby_set]
                    if override:
                        detail["standby_override"] = override
                issue["messages"][0]["audience"] = self._audience(recipients, False)
            p["issues"].append(issue)
            for t in p["tasks"]:
                if t["id"] in task_ids:
                    if t["status"] != "blocked":
                        t["before_block"] = t["status"]
                    t["status"] = "blocked"
            detail.update(text=f"发起议题：{issue['title']}", issue_id=issue["id"], recipients=recipients)
            if wake_recipients is not None:
                detail["wake_recipients"] = wake_recipients
            result = issue
        elif action == "thread_agenda_set":
            valid_agents = {ag["id"] for ag in state["agents"]}
            issue_id = a.get("issue_id")
            agenda = dorder.clean_agenda(a.get("agenda"), valid_agents, actor, Invalid)
            if issue_id:
                issue = get(p["issues"], issue_id, "议题")
                if agenda:
                    issue["agenda"] = agenda
                else:
                    issue.pop("agenda", None)
                detail.update(text=f"更新议题议程：{agenda['goal']}" if agenda else "已清空议题议程", issue_id=issue_id, recipients=[])
            else:
                if agenda:
                    p["chat_agenda"] = agenda
                else:
                    p.pop("chat_agenda", None)
                detail.update(text=f"更新群聊议程：{agenda['goal']}" if agenda else "已清空群聊议程", thread="project", recipients=[])
            result = {"agenda": agenda}
        elif action == "thread_order_set":
            valid_agents = {ag["id"] for ag in state["agents"]}
            issue_id = a.get("issue_id")
            if issue_id:
                issue = get(p["issues"], issue_id, "议题")
                order_cfg = dorder.clean_order(a.get("order"), valid_agents, issue.get("order"), Invalid)
                if order_cfg:
                    issue["order"] = order_cfg
                else:
                    issue.pop("order", None)
                mode_name = "圆桌轮流" if order_cfg and order_cfg["mode"] == "roundtable" else "并行广播"
                detail.update(text=f"议题讨论模式设为：{mode_name}", issue_id=issue_id, recipients=[])
            else:
                order_cfg = dorder.clean_order(a.get("order"), valid_agents, p.get("chat_order"), Invalid)
                if order_cfg:
                    p["chat_order"] = order_cfg
                else:
                    p.pop("chat_order", None)
                mode_name = "圆桌轮流" if order_cfg and order_cfg["mode"] == "roundtable" else "并行广播"
                detail.update(text=f"项目群聊模式设为：{mode_name}", thread="project", recipients=[])
            result = {"order": order_cfg}
        elif action == "standby_set":
            agent_id = a.get("agent_id")
            member_obj = get(state["agents"], agent_id, "成员")
            standby_flag = a.get("standby")
            if not isinstance(standby_flag, bool):
                raise Invalid("休眠状态必须是布尔值。")
            current_standby = list(dict.fromkeys(p.get("standby_members") or []))
            if standby_flag:
                if agent_id not in current_standby:
                    current_standby.append(agent_id)
            else:
                current_standby = [m for m in current_standby if m != agent_id]
            p["standby_members"] = current_standby
            detail.update(
                text=f"{member_obj['name']} 已设为休眠待命（省 Token，仅用户点名时唤醒）" if standby_flag else f"{member_obj['name']} 已恢复常规参与",
                agent_id=agent_id, standby=standby_flag, recipients=[],
            )
            result = {"standby_members": current_standby}
        elif action == "converge_request":
            if p.get("closed"):
                raise Invalid("任务已结束，不能再请求起草收敛小结。")
            if p.get("paused"):
                raise Invalid("任务处于暂停状态，请先恢复派发。")
            agent_id = a.get("agent_id")
            member_obj = get(state["agents"], agent_id, "成员")
            issue_id = a.get("issue_id")
            issue = get(p["issues"], issue_id, "议题") if issue_id else None
            if issue is not None:
                if issue.get("archived") or issue["status"] != "open":
                    raise Invalid("只能对未解决的议题请求起草收敛小结。")
                if agent_id not in issue["members"]:
                    raise Invalid("请先将该成员加入此议题，或选择议题内成员。")
            elif agent_id not in members:
                raise Invalid("请选择当前项目内的成员。")
            req_id = text(a.get("request_id") or uid("convreq"), "请求编号", 120)
            req_note = ""
            if a.get("note") is not None:
                if not isinstance(a.get("note"), str) or len(a.get("note").strip()) > 600:
                    raise Invalid("补充要求不能超过 600 字。")
                req_note = a.get("note").strip()
            draft_record = {
                "request_id": req_id,
                "actor": agent_id,
                "requested_by": actor,
                "requested": now(),
                "status": "requested",
                "note": req_note,
                "title": "",
                "summary": "",
                "options": [],
                "submitted": None,
                "error": "",
            }
            if p.get("demo"):
                # Demo projects never wake real models; provide a clearly labeled
                # simulated draft so the user can try the full review/edit/run UI.
                base_title = (issue["title"] if issue is not None else (p.get("chat_agenda") or {}).get("goal") or p["title"])[:120]
                note_part = f"\n按你的补充要求「{req_note}」已做重点归纳。" if req_note else ""
                draft_record.update(
                    status="ready",
                    demo_simulated=True,
                    title=base_title,
                    summary=f"【演示模拟草稿 · 未调用真实模型】{member_obj['name']} 已根据当前讨论整理小结：各方对核心目标已基本对齐，主要分歧在改动范围与保守兜底策略。{note_part}\n你可以直接修改这段文字和下方 A/B 方案，再发布或立即采纳运行。",
                    options=[
                        {"id": uid("option"), "title": "方案 A：最小改动先上线", "detail": "先解决核心痛点并补充单测，风险低、见效快。"},
                        {"id": uid("option"), "title": "方案 B：一次性完整重构", "detail": "结构更彻底，但涉及改动面较大，需额外回归验证。"},
                    ],
                    submitted=now(),
                )
            if issue is not None:
                issue["converge_draft"] = draft_record
            else:
                p["chat_converge_draft"] = draft_record
            standby_set = set(p.get("standby_members") or [])
            detail.update(
                text=f"请 {member_obj['name']} 起草讨论收敛小结与方案选项（请求号 {req_id}）",
                request_id=req_id,
                agent_id=agent_id,
                recipients=[] if p.get("demo") else [agent_id],
                wake_recipients=[] if p.get("demo") else [agent_id],
                **({"note": req_note} if req_note else {}),
                **({"issue_id": issue["id"]} if issue is not None else {"thread": "project"}),
                **({"standby_override": [agent_id]} if (not p.get("demo") and agent_id in standby_set) else {}),
            )
            result = draft_record
        elif action == "converge":
            if p.get("closed"):
                raise Invalid("任务已结束，不能再提交收敛小结。")
            issue_id = a.get("issue_id")
            issue = get(p["issues"], issue_id, "议题") if issue_id else None
            if issue is not None:
                if issue.get("archived"):
                    raise Invalid("议题已回收，请先恢复。")
                if issue["status"] != "open":
                    raise Invalid("议题已解决，无需再收敛。")
                thread_members = list(issue["members"])
                order_cfg = issue.get("order")
                existing_draft = issue.get("converge_draft")
            else:
                thread_members = list(members)
                order_cfg = p.get("chat_order")
                existing_draft = p.get("chat_converge_draft")

            # Draft submission path: member requested by user submits a draft for user review/editing.
            req_id = a.get("request_id")
            if req_id:
                if not existing_draft or existing_draft.get("request_id") != req_id:
                    raise Invalid("找不到对应的收敛起草请求，或该草稿已处理。")
                if actor != "user" and actor != existing_draft.get("actor"):
                    raise Invalid("只有被用户指定起草的成员可提交此草稿。")
                if a.get("status") == "failed":
                    err_msg = text(a.get("error") or "起草失败", "失败原因", 1000)
                    existing_draft.update(status="failed", error=err_msg, submitted=now())
                    detail.update(
                        text=f"收敛草稿起草失败：{err_msg[:120]}",
                        request_id=req_id, recipients=[],
                        **({"issue_id": issue["id"]} if issue is not None else {"thread": "project"}),
                    )
                    result = existing_draft
                else:
                    summary_text = text(a.get("summary"), "讨论小结", 4000)
                    raw_opts = a.get("options")
                    if not isinstance(raw_opts, list) or not 2 <= len(raw_opts) <= 4:
                        raise Invalid("请提供 2-4 个供用户审改的方案选项。")
                    clean_opts = [
                        {"id": uid("option"), "title": text(o.get("title"), "方案名称", 150), "detail": text(o.get("detail"), "方案影响", 2000)}
                        for o in raw_opts if isinstance(o, dict)
                    ]
                    if len(clean_opts) != len(raw_opts):
                        raise Invalid("每个选项必须包含 title 与 detail。")
                    draft_title = (a.get("title") or "").strip()[:150]
                    existing_draft.update(
                        status="ready", title=draft_title, summary=summary_text,
                        options=clean_opts, submitted=now(), error="",
                    )
                    notice = {
                        "id": uid("message"), "actor": actor,
                        "body": f"【收敛草稿已就绪】{summary_text[:240]}{'…' if len(summary_text) > 240 else ''}\n请点群聊顶部「审改并运行」修改或采纳。",
                        "created": now(), "attachments": [], "convergence": True, "mentions_user": True,
                        "audience": self._audience([], True),
                    }
                    if issue is not None:
                        issue["messages"].append(notice)
                        self._note_user_mention(project=p, message=notice, issue_id=issue["id"])
                    else:
                        p["chat"].append(notice)
                        self._note_user_mention(project=p, message=notice)
                    detail.update(
                        text=f"收敛草稿已提交，待用户审改运行",
                        request_id=req_id, recipients=[],
                        **({"issue_id": issue["id"]} if issue is not None else {"thread": "project"}),
                    )
                    result = existing_draft
            else:
                mod = dorder.resolve_moderator(p, order_cfg, thread_members)
                if actor != "user" and actor != mod:
                    raise Invalid("只有当前主持人（默认方案监督）或用户可提交讨论小结与选项。")
                summary_text = text(a.get("summary"), "讨论小结", 4000)
                raw_opts = a.get("options")
                if not isinstance(raw_opts, list) or not 2 <= len(raw_opts) <= 4:
                    raise Invalid("请提供 2-4 个供用户选择的方案选项。")
                clean_opts = [
                    {"id": uid("option"), "title": text(o.get("title"), "方案名称", 150), "detail": text(o.get("detail"), "方案影响", 2000)}
                    for o in raw_opts if isinstance(o, dict)
                ]
                if len(clean_opts) != len(raw_opts):
                    raise Invalid("每个选项必须包含 title 与 detail。")
                conv_record = {
                    "summary": summary_text,
                    "actor": actor,
                    "created": now(),
                    "round": int((order_cfg or {}).get("round") or 1),
                }
                auto_idx = a.get("resolve_option_index")
                will_auto_resolve = (
                    actor == "user"
                    and isinstance(auto_idx, int)
                    and not isinstance(auto_idx, bool)
                    and 0 <= auto_idx < len(clean_opts)
                )
                from_project_chat = issue is None
                if issue is None:
                    agenda_goal = (p.get("chat_agenda") or {}).get("goal")
                    conv_title = text(a.get("title") or agenda_goal or "讨论收敛方案", "收敛标题", 150)
                    task_ids = [tid for tid in (a.get("task_ids") or []) if isinstance(tid, str)]
                    for tid in task_ids:
                        t = get(p["tasks"], tid, "关联板块")
                        if t.get("archived") or t["status"] == "done":
                            raise Invalid("关联板块已回收或已验收，不能阻塞。")
                    issue_members = list(dict.fromkeys(thread_members))
                    issue = {
                        "id": uid("issue"), "title": conv_title, "creator": actor,
                        "members": issue_members, "task_ids": list(dict.fromkeys(task_ids)),
                        "status": "open", "options": clean_opts, "choice": None, "decision_note": "",
                        "convergence": conv_record,
                        "messages": [{
                            "id": uid("message"), "actor": actor,
                            "body": f"【讨论小结】{summary_text}", "created": now(),
                            "attachments": [], "convergence": True, "mentions_user": not will_auto_resolve,
                            "audience": self._audience([], not will_auto_resolve),
                        }],
                        "created": now(),
                    }
                    p["issues"].append(issue)
                    p.pop("chat_converge_draft", None)
                    for t in p["tasks"]:
                        if t["id"] in issue["task_ids"] and t["status"] != "blocked":
                            t["before_block"] = t["status"]
                            t["status"] = "blocked"
                    notice_body = (
                        f"【讨论小结 · 已采纳】{summary_text}\n已采用「{clean_opts[auto_idx]['title']}」，请各成员按此推进。"
                        if will_auto_resolve
                        else f"【讨论小结】{summary_text}\n已整理为「{conv_title}」的 {len(clean_opts)} 个选项，进入右栏「需要我决定」。"
                    )
                    notice = {
                        "id": uid("message"), "actor": actor,
                        "body": notice_body, "created": now(),
                        "attachments": [], "convergence": True, "mentions_user": not will_auto_resolve,
                        "audience": self._audience([], not will_auto_resolve),
                    }
                    p["chat"].append(notice)
                    if not will_auto_resolve:
                        self._note_user_mention(project=p, message=notice)
                        self._note_user_mention(project=p, message=issue["messages"][0], issue_id=issue["id"])
                    if isinstance(p.get("chat_order"), dict):
                        p["chat_order"].update(queue=[], current_speaker=None, awaiting_moderator=False)
                else:
                    issue["options"] = clean_opts
                    issue["convergence"] = conv_record
                    issue.pop("converge_draft", None)
                    msg = {
                        "id": uid("message"), "actor": actor,
                        "body": f"【讨论小结】{summary_text}", "created": now(),
                        "attachments": [], "convergence": True, "mentions_user": not will_auto_resolve,
                        "audience": self._audience([], not will_auto_resolve),
                    }
                    issue["messages"].append(msg)
                    if not will_auto_resolve:
                        self._note_user_mention(project=p, message=msg, issue_id=issue["id"])
                    if isinstance(issue.get("order"), dict):
                        issue["order"].update(queue=[], current_speaker=None, awaiting_moderator=False)

                if will_auto_resolve:
                    chosen_opt = clean_opts[auto_idx]
                    self._apply(
                        db, state, "resolve",
                        {
                            "project_id": p["id"],
                            "issue_id": issue["id"],
                            "choice": chosen_opt["id"],
                            "note": summary_text,
                            "merge_to_chat": False if from_project_chat else bool(a.get("merge_to_chat")),
                            "archive_after": True if from_project_chat else bool(a.get("archive_after")),
                        },
                        actor="user",
                    )
                    detail.update(
                        text=f"审改小结并直接采纳「{chosen_opt['title']}」：{issue['title']}",
                        issue_id=issue["id"], recipients=[],
                    )
                    result = {"issue_id": issue["id"], "title": issue["title"], "options": clean_opts, "convergence": conv_record, "resolved_choice": chosen_opt["id"], "archived": bool(issue.get("archived"))}
                else:
                    detail.update(
                        text=f"提交讨论小结与 {len(clean_opts)} 个方案：{issue['title']}",
                        issue_id=issue["id"], recipients=[],
                    )
                    result = {"issue_id": issue["id"], "title": issue["title"], "options": clean_opts, "convergence": conv_record}
        elif action == "message":
            issue = get(p["issues"], a.get("issue_id"), "议题")
            if issue.get("archived"):
                raise Invalid("议题已回收，请先恢复后发言。")
            if actor != "user" and actor not in issue["members"]:
                raise Invalid("请先由用户邀请加入此议题。")
            body = text(a.get("body"), "消息", 12000)
            attachments = a.get("attachments", [])
            if not isinstance(attachments, list) or len(attachments) > 5:
                raise Invalid("一条消息最多 5 个附件。")
            clean = self._attachments(attachments, p["id"])
            stance = dorder.parse_stance(body, a.get("stance"), Invalid)
            reply_to = a.get("reply_to")
            if reply_to is not None and reply_to != "":
                if not isinstance(reply_to, str) or not any(m["id"] == reply_to for m in issue["messages"]):
                    raise Invalid("引用的消息不存在于当前议题中。")
            else:
                reply_to = None
            addressed, unknown = self._mentions(
                state, body, [m for m in issue["members"] if m != actor], a.get("mentions"))
            wants_user = self._addresses_user(state, body, a.get("mentions"))
            order_cfg = issue.get("order")
            message = {"id": uid("message"), "actor": actor, "body": body, "created": now(), "attachments": clean}
            if stance:
                message["stance"] = stance
            if reply_to:
                message["reply_to"] = reply_to
            standby_set = set(p.get("standby_members") or [])
            if isinstance(order_cfg, dict) and order_cfg.get("mode") == "roundtable":
                audience, wake_list, extra_user, rt_meta = dorder.advance_roundtable(
                    p, order_cfg, actor, addressed, issue["members"], issue.get("agenda"), message["id"], Invalid, standby=standby_set
                )
                if extra_user:
                    wants_user = True
                if actor == "user" and addressed is not None:
                    override = [m for m in wake_list if m in standby_set]
                    if override:
                        detail["standby_override"] = override
                else:
                    blocked_sb = [m for m in wake_list if m in standby_set]
                    wake_list = [m for m in wake_list if m not in standby_set]
                    if blocked_sb:
                        detail["standby_blocked"] = blocked_sb
                detail["wake_recipients"] = wake_list
                if rt_meta:
                    detail["roundtable"] = rt_meta
            else:
                audience = (addressed if addressed is not None
                            else [m for m in issue["members"] if m != actor])
                if actor == "user":
                    if addressed is not None:
                        override = [m for m in audience if m in standby_set]
                        if override:
                            detail["standby_override"] = override
                    else:
                        audience = [m for m in audience if m not in standby_set]
                else:
                    allowed = issue_dispatch_members(issue)
                    wake_list = [member for member in audience if member in allowed and member not in standby_set]
                    blocked_sb = [member for member in audience if member in standby_set]
                    if blocked_sb:
                        detail["standby_blocked"] = blocked_sb
                    detail["wake_recipients"] = wake_list
            issue["messages"].append(message)
            if wants_user:
                message["mentions_user"] = True
                self._note_user_mention(project=p, message=message, issue_id=issue["id"])
            if actor == "user":
                issue.pop("wake_invites", None)
            message["audience"] = self._audience(audience, wants_user)
            detail.update(text=body[:300], issue_id=issue["id"], message_id=message["id"],
                          audience=message["audience"], recipients=audience)
            if stance:
                detail["stance"] = stance
            if reply_to:
                detail["reply_to"] = reply_to
            if addressed is not None:
                detail["mentions"] = addressed
            if wants_user:
                detail["mentions_user"] = True
            if unknown:
                detail["unrecognized_mentions"] = unknown
            result = message
        elif action == "project_message":
            # Project-level chat exists independently of any issue, so a project
            # keeps one durable conversation even with no open topic.
            if p["demo"] and actor != "user":
                raise Invalid("演示任务不会请求真实成员。")
            if p.get("closed"):
                raise Invalid("任务已结束，项目群聊为只读记录。")
            body = text(a.get("body"), "消息", 12000)
            attachments = a.get("attachments", [])
            if not isinstance(attachments, list) or len(attachments) > 5:
                raise Invalid("一条消息最多 5 个附件。")
            clean = self._attachments(attachments, p["id"])
            stance = dorder.parse_stance(body, a.get("stance"), Invalid)
            reply_to = a.get("reply_to")
            if reply_to is not None and reply_to != "":
                if not isinstance(reply_to, str) or not any(m["id"] == reply_to for m in p["chat"]):
                    raise Invalid("引用的消息不存在于项目群聊中。")
            else:
                reply_to = None
            order_cfg = p.get("chat_order")
            is_roundtable = isinstance(order_cfg, dict) and order_cfg.get("mode") == "roundtable"
            if actor != "user" and not is_roundtable:
                latest_user = max((n for n, m in enumerate(p["chat"]) if m["actor"] == "user"), default=-1)
                if len(p["chat"]) - latest_user - 1 >= 4:
                    raise Invalid("等待用户回复后再继续发言，避免成员之间无限互发。")
            addressed, unknown = self._mentions(
                state, body, [m for m in sorted(members) if m != actor], a.get("mentions"))
            wants_user = self._addresses_user(state, body, a.get("mentions"))
            message = {"id": uid("message"), "actor": actor, "body": body, "created": now(), "attachments": clean}
            if stance:
                message["stance"] = stance
            if reply_to:
                message["reply_to"] = reply_to
            standby_set = set(p.get("standby_members") or [])
            if is_roundtable:
                ordered_members = [m for m in dict.fromkeys([
                    *(p.get("assignments") or {}).values(),
                    *(p.get("discussion_members") or []),
                    *sorted(members),
                ]) if m in members]
                audience, wake_list, extra_user, rt_meta = dorder.advance_roundtable(
                    p, order_cfg, actor, addressed, ordered_members, p.get("chat_agenda"), message["id"], Invalid, standby=standby_set
                )
                if extra_user:
                    wants_user = True
                if actor == "user" and addressed is not None:
                    override = [m for m in wake_list if m in standby_set]
                    if override:
                        detail["standby_override"] = override
                else:
                    blocked_sb = [m for m in wake_list if m in standby_set]
                    wake_list = [m for m in wake_list if m not in standby_set]
                    if blocked_sb:
                        detail["standby_blocked"] = blocked_sb
                detail["wake_recipients"] = wake_list
                if rt_meta:
                    detail["roundtable"] = rt_meta
            else:
                audience = (addressed if addressed is not None
                            else [m for m in sorted(members) if m != actor])
                if actor == "user":
                    if addressed is not None:
                        override = [m for m in audience if m in standby_set]
                        if override:
                            detail["standby_override"] = override
                    else:
                        audience = [m for m in audience if m not in standby_set]
                else:
                    blocked_sb = [m for m in audience if m in standby_set]
                    if blocked_sb:
                        detail["standby_blocked"] = blocked_sb
                    detail["wake_recipients"] = [m for m in audience if m not in standby_set]
            p["chat"].append(message)
            if wants_user:
                message["mentions_user"] = True
                self._note_user_mention(project=p, message=message)
            message["audience"] = self._audience(audience, wants_user)
            detail.update(text=body[:300], message_id=message["id"], thread="project",
                          audience=message["audience"], recipients=audience)
            if stance:
                detail["stance"] = stance
            if reply_to:
                detail["reply_to"] = reply_to
            if addressed is not None:
                detail["mentions"] = addressed
            if wants_user:
                detail["mentions_user"] = True
            if unknown:
                detail["unrecognized_mentions"] = unknown
            result = message
        elif action == "invite":
            issue = get(p["issues"], a.get("issue_id"), "议题")
            if issue.get("archived"):
                raise Invalid("议题已回收，请先恢复。")
            member = get(state["agents"], a.get("agent_id"), "成员")
            if member["id"] not in issue["members"]:
                issue["members"].append(member["id"])
            allowed = issue.setdefault("wake_invites", [])
            if member["id"] not in allowed:
                allowed.append(member["id"])
            detail.update(text=f"邀请 {member['name']} 加入议题", recipients=[member["id"]], issue_id=issue["id"])
        elif action == "remove_member":
            issue = get(p["issues"], a.get("issue_id"), "议题")
            if issue.get("archived"):
                raise Invalid("议题已回收，请先恢复。")
            member = get(state["agents"], a.get("agent_id"), "成员")
            if member["id"] not in issue["members"]:
                raise Invalid("此成员不在该议题中。")
            # The planner is the supervisor of the thread; removing it would leave
            # the issue without the role the user assigned.
            if member["id"] == p["assignments"].get("planner"):
                raise Invalid("不能移除本项目的方案与监督成员，请先调整分工。")
            if len(issue["members"]) <= 1:
                raise Invalid("议题需要至少保留一名成员。")
            issue["members"] = [m for m in issue["members"] if m != member["id"]]
            # Messages already written stay: history is what was said to whom at
            # the time, and rewriting it would misrepresent the record.
            detail.update(text=f"将 {member['name']} 移出议题", recipients=[member["id"]],
                          issue_id=issue["id"], removed_member=member["id"])
            result = issue

        elif action == "resolve":
            issue = get(p["issues"], a.get("issue_id"), "议题")
            if issue.get("archived"):
                raise Invalid("议题已回收，请先恢复。")
            if issue["status"] != "open":
                raise Invalid("此议题已经处理，请刷新。")
            had_options = bool(issue["options"])
            if had_options:
                option = get(issue["options"], a.get("choice"), "选项")
                issue["choice"] = option["id"]
                note = f"采用：{option['title']}"
            else:
                note = "用户确认议题已解决"
            issue.update(status="resolved", decision_note=a.get("note", "").strip()[:6000], resolved=now())
            issue.pop("converge_draft", None)
            issue["messages"].append({"id": uid("message"), "actor": "user", "body": note + ("\n" + issue["decision_note"] if issue["decision_note"] else ""), "created": now(), "attachments": [], "decision": True})
            for t in p["tasks"]:
                if t["id"] in issue["task_ids"] and t["status"] == "blocked" and not any(other["status"] == "open" and not other.get("archived") and t["id"] in other["task_ids"] for other in p["issues"]):
                    t["status"] = t.pop("before_block", "queued" if t["dispatched"] else "todo")
            merge_to_chat = a.get("merge_to_chat") is True
            archive_after = a.get("archive_after") is True
            if merge_to_chat:
                summary_line = f"【议题归档】已解决「{issue['title']}」：{note}"
                if issue["decision_note"]:
                    summary_line += f"\n结论：{issue['decision_note'][:500]}"
                summary_line += f"\n（原议题 {len(issue['messages'])} 条记录已收起，可在记录回收区恢复回看）"
                p["chat"].append({
                    "id": uid("message"), "actor": "user", "body": summary_line,
                    "created": now(), "attachments": [], "decision": True,
                    "archived_issue_id": issue["id"], "audience": self._audience([], False),
                })
                issue["merged_to_chat"] = True
            if archive_after:
                issue["archived"] = True
                issue["archived_at"] = now()
            standby_set = set(p.get("standby_members") or [])
            # Closing a finished discussion/bug-fix with archive_after and no pending options
            # should not wake everyone up again; an option choice still notifies active members.
            if archive_after and not had_options:
                wake_list = []
            else:
                wake_list = [m for m in issue["members"] if m not in standby_set]
            detail.update(
                text=note + ("（已并入主群并收起）" if archive_after else ""),
                issue_id=issue["id"], recipients=issue["members"], wake_recipients=wake_list,
                merged_to_chat=merge_to_chat, archived=archive_after,
            )
            result = issue
        elif action == "issue_merge_archive":
            issue = get(p["issues"], a.get("issue_id"), "议题")
            if issue.get("archived"):
                raise Invalid("议题已在回收区。")
            if issue["status"] != "resolved":
                raise Invalid("只能把已解决的议题并入主群并收起。")
            if not issue.get("merged_to_chat"):
                choice_title = next((o["title"] for o in issue.get("options", []) if o["id"] == issue.get("choice")), "")
                conclusion = f"采用：{choice_title}" if choice_title else "已解决"
                summary_line = f"【议题归档】「{issue['title']}」：{conclusion}"
                if issue.get("decision_note"):
                    summary_line += f"\n结论：{issue['decision_note'][:500]}"
                summary_line += f"\n（原议题 {len(issue['messages'])} 条记录已收起，可在记录回收区恢复回看）"
                p["chat"].append({
                    "id": uid("message"), "actor": "user", "body": summary_line,
                    "created": now(), "attachments": [], "decision": True,
                    "archived_issue_id": issue["id"], "audience": self._audience([], False),
                })
                issue["merged_to_chat"] = True
            issue["archived"] = True
            issue["archived_at"] = now()
            detail.update(text=f"已将「{issue['title']}」并入主群并收起", issue_id=issue["id"], recipients=[])
            result = issue
        elif action == "report_request":
            # A follow-up report is asked for by hand, so it must work while the
            # project is still running — that is the whole point of "上次汇报以来".
            # Only the reporter is woken; naming the user or the supervisor here
            # would multiply turns for something one member writes.
            reporter = p["assignments"]["reporter"]
            if p["closed"]:
                raise Invalid("项目已结束，只能查看历史汇报。")
            if p["paused"]:
                raise Invalid("请先恢复派发。")
            client_id = text(a.get("request_id"), "汇报请求号", 120) or ""
            if not client_id:
                raise Invalid("缺少汇报请求号，面板会重试。")
            existing = next((r for r in p.setdefault("reports", [])
                             if r.get("request_id") == client_id), None)
            if existing:
                # A double click or a retried POST must land on the same record,
                # not queue a second wake for the reporter. The event still needs
                # its own text and an empty audience: an event without recipients
                # would broadcast to the whole project and wake everyone up.
                detail = None  # a duplicate is not an event; it must not wake anyone
                result = existing
            else:
                entry = {"id": uid("report"), "request_id": client_id,
                         "requested_by": actor, "requested": now(),
                         "status": "queued", "body": "", "submitted": None,
                         "actor": None, "covered_to": (db.execute('SELECT COALESCE(MAX(seq),0) FROM events WHERE project=?',(p["id"],)).fetchone()[0]),
                         "error": ""}
                p["reports"].append(entry)
                # The reporter submits with the request id, so it has to be in the
                # wake text: a report_id alone would leave them unable to answer.
                detail.update(text=(f"{actor} 请求生成项目跟进汇报（请求号 {client_id}）"
                                    if actor == "user"
                                    else f"请生成项目跟进汇报（请求号 {client_id}）：覆盖上次汇报以来的改动、验证与部署状态、阻碍与下一步建议"),
                              report_id=entry["id"], request_id=client_id,
                              requested_by=actor, recipients=[reporter])
                result = entry
        elif action == "summary_request":
            reporter = p["assignments"]["reporter"]
            # The user may always ask. Otherwise only the progress supervisor may,
            # because that is the role that judges a stage finished. A supervisor
            # who also reports is the one caller that must not be turned away:
            # "ask yourself" was refused, and refusing it here too left that role
            # with no way to record a stage at all. So for that caller the same
            # call becomes the submission, which is why `body` is accepted.
            if actor != "user" and actor != p["assignments"]["planner"]:
                raise Invalid("只有用户或当前进度监督可以请求阶段汇总。")
            self_only = actor == reporter
            if p["paused"]:
                raise Invalid("请先恢复派发。")
            stage = a.get("issue_id") or None
            if stage:
                # A stage summary is scoped to one issue and the boards it lists,
                # so it can land while the rest of the project is still moving.
                scope, issue = self._stage_ready(p, stage)
                revision = 1 + sum(1 for s in p.get("stages", [])
                                   if s.get("issue_id") == stage)
                entry = {"id": uid("stage"), "issue_id": stage,
                         "title": issue["title"] if issue else "",
                         "task_ids": [t["id"] for t in scope],
                         "revision": revision, "requested_by": actor,
                         "requested": now(), "status": "requested",
                         "body": "", "submitted": None, "actor": None}
                body = a.get("body")
                if self_only:
                    if not isinstance(body, str) or not body.strip():
                        raise Invalid("你同时是汇总负责人：请带上 body，一次完成这个阶段的汇总。")
                    entry.update(body=text(body, "阶段汇总", 30000), status="submitted",
                                 submitted=now(), actor=actor, self_submitted=True)
                p.setdefault("stages", []).append(entry)
                detail.update(text=(f"阶段汇总已提交：{entry['title'] or '已验收板块'}" if self_only else
                                    f"进度监督判断阶段完成，请整理阶段汇总：{entry['title'] or '已验收板块'}"),
                              requested_by=actor, issue_id=stage,
                              stage_id=entry["id"], stage_revision=revision,
                              task_ids=entry["task_ids"],
                              recipients=[] if self_only else [reporter])
                result = entry
            else:
                if self_only:
                    # Project scope has a real target to submit to, so the request
                    # is still pointless: say which call does the work.
                    raise Invalid("你同时是汇总负责人，不需要向自己请求汇总；请直接提交。")
                self._ready(p)
                if p["summary_requested"]:
                    raise Invalid("已请求汇总，请等待负责人响应。")
                p["summary_requested"] = True
                detail.update(text=("请整理方案、执行、核验与未完成事项" if actor == "user"
                                    else f"进度监督判断本阶段完成，请整理阶段汇总"),
                              requested_by=actor, recipients=[reporter])
        elif action == "report_submit":
            # Only the reporter writes the report, and only against a request the
            # panel actually made. Everything else is a client bug worth refusing.
            if actor != p["assignments"]["reporter"]:
                raise Invalid("只有当前汇总负责人可以提交跟进汇报。")
            request_id = text(a.get("request_id"), "汇报请求号", 120) or ""
            entry = next((r for r in p.setdefault("reports", [])
                          if r.get("request_id") == request_id), None)
            if not entry:
                raise Invalid("找不到这条汇报请求，请刷新后重试。")
            if entry.get("submitted"):
                # A retried submit keeps the first body: the record is the report,
                # and no second event is written — an event without recipients
                # reads as "everyone", which would wake the whole project.
                detail = None
                result = entry
            else:
                entry.update(body=text(a.get("body"), "跟进汇报", 40000),
                             status="submitted", submitted=now(), actor=actor,
                             error="",
                             covered_to=(db.execute('SELECT COALESCE(MAX(seq),0) '
                                                    'FROM events WHERE project=?',
                                                    (p["id"],)).fetchone()[0]))
                detail.update(text="跟进汇报已生成", report_id=entry["id"],
                              recipients=[])
                result = entry
        elif action == "report_fail":
            reporter = p["assignments"]["reporter"]
            if actor != reporter and actor != "user":
                raise Invalid("只有汇总负责人或用户可标记汇报失败。")
            request_id = text(a.get("request_id"), "汇报请求号", 120) or ""
            entry = next((r for r in p.setdefault("reports", [])
                          if r.get("request_id") == request_id), None)
            if not entry:
                raise Invalid("找不到这条汇报请求，请刷新后重试。")
            if not entry.get("submitted"):
                entry.update(status="failed", error=text(a.get("error"), "失败原因", 2000))
                detail.update(text="生成跟进汇报失败，可重试", report_id=entry["id"],
                              recipients=["user"])
                result = entry
            else:
                result = entry
        elif action == "summary_submit":
            if actor != p["assignments"]["reporter"]:
                raise Invalid("只有当前汇总负责人可提交汇总。")
            stage_id = a.get("stage_id")
            if not stage_id and a.get("issue_id"):
                # Submitting straight against an issue: the reporter — and the
                # supervisor who also reports — names the stage itself instead of
                # waiting for a request it is not allowed to send to itself. The
                # record is created here, so it persists exactly like a requested
                # one and the panel lists it the same way. A stage already
                # summarised stays as it is: a second call must not quietly add a
                # revision, so rework goes through an explicit new request.
                issue_id = a["issue_id"]
                earlier = [s for s in p.get("stages", [])
                           if s.get("issue_id") == issue_id and s.get("submitted")]
                if earlier:
                    raise Invalid(f"这个议题的阶段汇总已提交（第 {earlier[-1]['revision']} 版）；"
                                  f"返修后请由监督按该议题发一次新的阶段请求。")
                scope, issue = self._stage_ready(p, issue_id)
                stage = {"id": uid("stage"), "issue_id": issue_id,
                         "title": issue["title"] if issue else "",
                         "task_ids": [t["id"] for t in scope], "revision": 1,
                         "requested_by": actor, "requested": None, "status": "submitted",
                         "body": "", "submitted": None, "actor": None,
                         "self_submitted": actor == p["assignments"]["planner"]}
                stage_id = stage["id"]
                p.setdefault("stages", []).append(stage)
            if stage_id:
                stage = get(p.get("stages", []), stage_id, "阶段汇总")
                if stage["status"] == "submitted" and stage.get("submitted"):
                    raise Invalid("该阶段已有汇总；返修后请按新修订再提交。")
                if p["paused"]:
                    raise Invalid("任务已暂停，暂不能提交阶段汇总。")
                stage.update(body=text(a.get("body"), "阶段汇总", 30000),
                             status="submitted", submitted=now(), actor=actor)
                detail.update(text=f"阶段汇总已提交：{stage['title'] or stage['id']}",
                              stage_id=stage_id, stage_revision=stage["revision"],
                              issue_id=stage.get("issue_id"))
                result = stage
            else:
                self._ready(p)
                # A supervisor that is also the reporter was told to "submit
                # directly", so requiring a prior request would deadlock it: the
                # request is refused for asking yourself. Submitting on your own
                # authority is allowed for exactly that case, and only once.
                supervisor_is_reporter = actor == p["assignments"]["planner"]
                if p["paused"]:
                    raise Invalid("任务已暂停，暂不能提交汇总。")
                if not p["summary_requested"] and not supervisor_is_reporter:
                    raise Invalid("用户尚未派发汇总，或任务已暂停。")
                if p["summary"] and supervisor_is_reporter and not p["summary_requested"]:
                    raise Invalid("本阶段汇总已提交；返修后请按新增阶段再汇总。")
                p["summary"] = {"body": text(a.get("body"), "汇总", 30000), "actor": actor,
                                "created": now(),
                                "self_submitted": bool(supervisor_is_reporter and not p["summary_requested"])}
                detail.update(text="汇总负责人提交了交付说明")
                result = p["summary"]
        else:
            raise Invalid("不支持的操作。")
        if detail is not None:
            # A duplicate request or a retried submit rewrites the same record and
            # writes no event: repeating a call must not become a second wake.
            self._event(db, p["id"], action, actor, detail)
        return result

    @staticmethod
    def _audience(recipients, to_user):
        """What the server actually targeted, in a form the panel can display.

        Three shapes only: one member, the user, or the whole thread. The panel
        says which, so a message that reached everyone never looks like a private
        note just because its text happens to name somebody.
        """
        people = [r for r in (recipients or []) if r]
        if not people:
            return {"kind": "user" if to_user else "none", "ids": []}
        if len(people) == 1 and not to_user:
            return {"kind": "member", "ids": people}
        if to_user and not people:
            return {"kind": "user", "ids": []}
        if to_user:
            return {"kind": "user_and_member", "ids": people}
        return {"kind": "group", "ids": people}

    def _addresses_user(self, state, body, explicit):
        """Whether this message is addressed to the user specifically.

        The panel shows a red dot with a count for these, and clears it once the
        user has actually looked. Three ways to address the user:

        - `@user`, `@我`, `@你` or the user's own label written in the text;
        - an explicit `mentions` list naming the user;
        - a body that starts with an address line for the user.

        Code spans and fenced blocks describe mentions instead of making them, so
        they are stripped first — the same rule the member mentions follow.
        """
        labels = USER_LABELS
        if isinstance(explicit, list):
            for item in explicit:
                if isinstance(item, str) and item.lstrip("@").strip() in labels:
                    return True
        scannable = re.sub(r"```.*?```", " ", body or "", flags=re.S)
        scannable = re.sub(r"`[^`]*`", " ", scannable)
        member_labels = {agent["name"] for agent in state["agents"] if agent.get("name")}
        tokens = self._scan_tokens(scannable, labels | member_labels)
        # "你" is ordinary prose far more often than it is an address — "codex 你检查
        # 一下" names codex, not the user. It only counts when the message is
        # explicitly written to the user and nobody else is named in it.
        explicit_user = {"user", "用户", "群主", "我"} & set(tokens)
        if "你" in tokens and not explicit_user:
            tokens = [t for t in tokens if t != "你"]
            if any(t for t in tokens if t not in labels):
                return False
        return any(token in labels for token in tokens)

    @staticmethod
    def _note_user_mention(project, message, issue_id=None):
        """Count one unread mention for the user, once per message.

        Repeating the same event must not inflate the count, so the message id is
        recorded as the key: a replayed delivery is ignored, and each issue keeps
        its own tally.
        """
        if message.get("actor") == "user":
            return
        seen = project.setdefault("user_mentions", [])
        if any(entry.get("message") == message["id"] for entry in seen):
            return
        seen.append({"message": message["id"], "issue_id": issue_id,
                     "created": message.get("created")})

    def mark_user_mentions_read(self, project_id, issue_id=None, message_ids=None):
        """Clear the unread marks the user has actually seen.

        Only the named messages are cleared. Opening a thread does not clear
        mentions that were never scrolled into view, and a different issue is
        untouched — the count must mean "not yet looked at".
        """
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            state = self._state(db.execute("SELECT body FROM workspace WHERE id=1").fetchone()[0])
            project = get(state["projects"], project_id, "项目")
            entries = project.setdefault("user_mentions", [])
            wanted = {m for m in (message_ids or []) if isinstance(m, str)}
            kept, cleared = [], []
            for entry in entries:
                same_issue = issue_id is None or entry.get("issue_id") == issue_id
                if (wanted and entry.get("message") in wanted) or (not wanted and same_issue):
                    cleared.append(entry.get("message"))
                else:
                    kept.append(entry)
            project["user_mentions"] = kept
            db.execute("UPDATE workspace SET body=? WHERE id=1", (json.dumps(state, ensure_ascii=False),))
        return {"cleared": cleared, "unread": len(kept)}

    def _mentions(self, state, body, candidates, explicit):
        """Who a message is addressed to.

        Naming one member must not wake everyone else — that is exactly what "the
        whole team acted on my @Codex" looks like from the panel. An explicit
        mention therefore wins; with no mention the whole thread is addressed, as
        before. The server resolves the names, so a client cannot widen the
        audience by sending its own recipient list.

        Explicit ids are preferred; a name written in the text is accepted for
        callers that only send text. A name nobody recognises is reported rather
        than ignored, so a typo cannot silently fall back to broadcasting.
        """
        known = {agent["id"]: agent["id"] for agent in state["agents"]}
        for agent in state["agents"]:
            label = agent.get("name") or ""
            if label:
                known.setdefault(label, agent["id"])
        resolved, unknown = [], []
        user_target = False
        if isinstance(explicit, list) and explicit:
            for item in explicit:
                target = known.get(item) if isinstance(item, str) else None
                if not target and isinstance(item, str):
                    target = known.get(item.lstrip("@"))
                if target:
                    resolved.append(target)
                elif isinstance(item, str) and item.lstrip("@").strip() in USER_LABELS:
                    # The user is a real addressee, not a typo: naming them must
                    # not be refused, and it never widens the member audience.
                    user_target = True
                else:
                    unknown.append(str(item))
        else:
            # Inline code and fenced blocks talk *about* mentions rather than
            # making one, so they are removed before scanning. Without this, a
            # message explaining `@codex` routing would be routed to codex — or,
            # as happened, refused because the backtick joined the token.
            scannable = re.sub(r"```.*?```", " ", body or "", flags=re.S)
            scannable = re.sub(r"`[^`]*`", " ", scannable)
            for token in self._scan_tokens(scannable, known.keys() | USER_LABELS):
                target = known.get(token)
                if target:
                    resolved.append(target)
                elif token in USER_LABELS:
                    # Writing @user addresses the user; it is resolved, not unknown.
                    user_target = True
                elif self._descriptive(token):
                    # `@N` in "shows an @N badge" is punctuation, not a person.
                    continue
                else:
                    # A name-shaped token that matches no member is reported, so a
                    # typo cannot silently fall back to notifying everyone.
                    unknown.append(token)
        chosen = [m for m in dict.fromkeys(resolved) if m in candidates]
        if not chosen:
            if unknown:
                raise Invalid("无法识别的 @ 对象：" + "、".join(sorted(set(unknown)))
                              + "。请改选成员列表中的对象；不写 @ 时会通知全组。")
            return ([] if resolved or user_target else None), []
        return chosen, sorted(set(unknown))

    # A token after @ is only a candidate when it looks like a name rather than
    # prose. "the @1 badge", "@ 后面", "me@example.com" and "a@b" are addressed to
    # nobody; treating them as unknown addressees rejected ordinary sentences.
    # An @ glued to ASCII word characters is usually an address ("me@example.com"),
    # but "BUG@DeepSeek" is a mention with no space before it. Character shape
    # cannot tell them apart, so the guard only rejects the case where what follows
    # is NOT a known name — that check happens per match in `_scan_tokens`.
    TOKEN = re.compile(r"@([^\s@,，。:：;；!！?？'\"()\[\]<>|`]+)")
    NAME = re.compile(r"[^\W\d_][\w.·-]*", re.UNICODE)
    NAME_CONTINUATION = re.compile(r"[\w·-]|\.(?=[\w.·-])")
    CJK = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]")
    WORD_BEFORE = re.compile(r"[0-9A-Za-z_.+-]")

    @classmethod
    def _scan_tokens(cls, text_value, labels=()):
        """Match complete display names before falling back to single tokens."""
        text_value = text_value or ""
        labels = sorted(labels, key=len, reverse=True)
        found = []
        consumed = 0
        for match in cls.TOKEN.finditer(text_value):
            start = match.start(1)
            if start < consumed:
                continue
            at = start - 1
            # An @ inside an address (local part before it) only counts when the
            # text right after it is a name we know; otherwise it is punctuation in
            # the middle of a word like "me@example.com" or "BUG@something".
            if at > 0 and cls.WORD_BEFORE.match(text_value[at - 1]) and not any(
                    text_value.startswith(label, start) for label in labels):
                continue
            for label in labels:
                end = start + len(label)
                if text_value.startswith(label, start) and not cls.NAME_CONTINUATION.match(text_value, end):
                    if label not in found:
                        found.append(label)
                    consumed = end
                    break
            else:
                token = match.group(1).strip().rstrip(".,;:!?）)]】」』、")
                # A token starting with a Chinese character can only be a label
                # written in Chinese (the user's own names) — an actual display
                # name is matched above. "一个@的BUG@..." is one sentence with an @
                # in the middle, so its "的BUG" is prose, not somebody to notify.
                if token[:1] and cls.CJK.match(token[:1]) and token not in labels:
                    continue
                if cls.NAME.fullmatch(token) and token not in found:
                    found.append(token)
        return found

    @staticmethod
    def _descriptive(token):
        """True when the token reads as punctuation or prose, not a person.

        Kept narrow on purpose: an ordinary unknown name still has to be reported
        so a typo cannot broadcast to everyone.
        """
        if not token:
            return True
        if token[0].isdigit():
            return True
        if not any(ch.isalnum() or ch in "_·" for ch in token):
            return True
        # A single capital letter is a placeholder in prose ("an @N badge",
        # "the @X slot"), not somebody to notify.
        if len(token) == 1 and token.isalpha():
            return True
        return False

    def _attachments(self, attachments, project_id):
        clean = []
        for attachment in attachments:
            attachment_id = attachment.get("id", "") if isinstance(attachment, dict) else ""
            if not isinstance(attachment_id, str) or len(attachment_id) != 24 or any(c not in "0123456789abcdef" for c in attachment_id):
                raise Invalid("附件无效。")
            # Only uploaded files in this workspace may be attached.
            manifest = self.path.parent / "uploads" / f"{attachment_id}.json"
            if not manifest.is_file():
                raise Invalid("附件不存在，请重新上传。")
            meta = json.loads(manifest.read_text(encoding="utf-8"))
            if meta.get("project") not in {None, project_id}:
                raise Invalid("附件属于其他项目，请在当前项目重新上传。")
            clean.append(meta)
        return clean

    @staticmethod
    def _workspace(value, create=False):
        value = text(value, "工作区路径", 1000)
        path = Path(value).expanduser()
        if not path.is_absolute():
            raise Invalid("请选择本地文件夹，或填写完整的绝对路径。")
        path = path.resolve()
        if not path.exists() and create:
            if not path.parent.is_dir():
                raise Invalid("新文件夹的上一级目录不存在，请先选择已有父文件夹。")
            path.mkdir()
        if not path.is_dir():
            raise Invalid("工作区文件夹不存在，请选择已有目录，或勾选创建新文件夹。")
        return str(path)

    @staticmethod
    def _models(state, members, selections):
        if not isinstance(selections, dict):
            raise Invalid("模型设置无效。")
        available = {a["id"]: a["app"] for a in state["agents"] if a["id"] in members}
        result = {}
        for member_id, selection in selections.items():
            if member_id not in available or not isinstance(selection, dict):
                raise Invalid("模型必须对应当前成员。")
            model, provider = selection.get("model"), selection.get("provider", "")
            effort = selection.get("reasoningEffort")
            if (not isinstance(model, str) or not 0 < len(model.strip()) <= 300
                    or not isinstance(provider, str) or len(provider) > 300
                    or (available[member_id] == "dsh" and not provider)):
                raise Invalid("请选择成员原应用提供的模型。")
            result[member_id] = {"model": model.strip(), "provider": provider}
            if effort:
                if not isinstance(effort, str) or len(effort) > 60 or available[member_id] == "antigravity":
                    raise Invalid("思考深度取值无效。")
                result[member_id]["reasoningEffort"] = effort
        return result

    def _confirm_discussion(self, db, state, project, args, actor):
        assignments = args.get("assignments")
        self._assignments(state, assignments)
        title = text(args.get("title"), "项目名称", 100)
        plan = text(args.get("goal"), "确认方案与交付标准", 6000)
        task_title = text(args.get("task_title"), "首个工作板块", 150)
        models = self._models(state, assignments.values(), args.get("models", {}))
        pid = project["id"]
        has_runtime = db.execute("SELECT 1 FROM sqlite_master WHERE name='native_bindings'").fetchone()
        if has_runtime:
            from .runtime import Runtime
            bindings = db.execute("SELECT agent,session FROM native_bindings WHERE project=?", (pid,)).fetchall()
            if (db.execute("SELECT 1 FROM native_jobs WHERE project=? AND status IN ('leased','uncertain')", (pid,)).fetchone()
                    or any(Runtime._session_status(db, agent, session) == "running" for agent, session in bindings)
                    or db.execute("SELECT 1 FROM native_jobs WHERE project=? AND status='delivered' AND event IS NOT NULL AND updated>?",
                                  (pid, time.time() - 3)).fetchone()):
                raise Invalid("讨论仍有原生执行在途，请等待结果后再确认。")
        workspace = self._workspace(args.get("workspace"), args.get("create_workspace") is True)
        if has_runtime:
            # Confirmation is the cutoff between discussing and executing.
            # Preserve the transcript while preventing replay of old wakes.
            last = db.execute("SELECT COALESCE(MAX(seq),0) FROM events WHERE project=?", (pid,)).fetchone()[0]
            for member_id in set(project["discussion_members"]) | set(assignments.values()):
                db.execute("INSERT INTO native_cursors VALUES(?,?,?) ON CONFLICT(project,agent) DO UPDATE SET seq=excluded.seq",
                           (pid, member_id, last))
            db.execute("DELETE FROM native_deferred WHERE project=?", (pid,))
            db.execute("UPDATE native_jobs SET status='cancelled' WHERE project=? AND status='queued'", (pid,))
            for member_id, session in bindings:
                old_workspace = project.get("discussion_workspaces", {}).get(member_id, project["workspace"])
                if Path(workspace) == Path(old_workspace):
                    continue
                db.execute("DELETE FROM native_bindings WHERE project=? AND agent=?", (pid, member_id))
                db.execute("UPDATE native_binding_meta SET generation=generation+1 WHERE project=? AND agent=?", (pid, member_id))
                db.execute("UPDATE native_resources SET status='unbound',detail=? WHERE project=? AND agent=? AND session=? AND status='active'",
                           ("立项后使用新的工作区；讨论会话保留", pid, member_id, session))
        project.pop("discussion_workspaces", None)
        project.update(title=title, goal=plan, assignments=assignments, models=models,
                       workspace=workspace, discussion=False, paused=False)
        self._event(db, pid, "discussion_confirm", actor, {"text": "用户确认方案并正式立项"})
        self._apply(db, state, "task_create", {"project_id": pid, "title": task_title,
                                              "owner": assignments["executor"], "acceptance": plan[:3000]}, actor)
        self._apply(db, state, "dispatch", {"project_id": pid}, actor)
        return project

    @staticmethod
    def _assignments(state, assignments):
        if not isinstance(assignments, dict) or set(assignments) != {"planner", "executor", "reporter"}:
            raise Invalid("请指定方案监督、执行和汇总负责人。")
        for member_id in assignments.values():
            get(state["agents"], member_id, "负责人")

    @staticmethod
    def _stage_ready(p, issue_id=None):
        """Whether a *stage* can be summarised, which is narrower than the project.

        A stage is one issue plus the boards it lists, or — with no issue named —
        every board that is already done. The whole-project gate stays as it was
        for the final summary; a stage summary must not wait for work that has not
        started, or it would never appear while the project is in progress.
        """
        issue = None
        if issue_id:
            issue = get(p["issues"], issue_id, "议题")
            if issue.get("archived"):
                raise Invalid("议题已回收，不能作为阶段汇总范围。")
            scope = [t for t in p["tasks"] if t["id"] in (issue.get("task_ids") or [])]
        else:
            scope = [t for t in p["tasks"] if not t.get("archived") and t["status"] == "done"]
        if not scope and not issue_id:
            raise Invalid("还没有已验收的板块，无法做阶段汇总。")
        unfinished = [t for t in scope if t["status"] != "done" and not t.get("archived")]
        if unfinished:
            raise Invalid(f"阶段内还有 {len(unfinished)} 个板块未验收，请先完成核验。")
        if issue is not None and issue["status"] == "open":
            raise Invalid("该议题尚未解决，先处理决定再做阶段汇总。")
        return scope, issue

    @staticmethod
    def _ready(p):
        visible = [t for t in p["tasks"] if not t.get("archived")]
        if not visible or any(t["status"] != "done" for t in visible) or any(i["status"] == "open" and not i.get("archived") for i in p["issues"]):
            raise Invalid("请先完成所有板块核验并处理未决议题。")

    @staticmethod
    def _demo(p):
        p["tasks"] = [
            {"id": "demo_api", "title": "接口与数据层", "acceptance": "接口覆盖任务、成员与消息，提供检查记录。", "owner": "deepseek", "status": "blocked", "before_block": "running", "evidence": "演示数据：已完成接口能力检查，发现实时推送能力缺失。", "review": "", "dispatched": True},
            {"id": "demo_ui", "title": "界面布局", "acceptance": "按确认的参考图实现任务总览与群聊侧栏。", "owner": "deepseek", "status": "running", "evidence": "演示数据：任务总览布局进行中。", "review": "", "dispatched": True},
        ]
        p["issues"] = [{"id": "demo_issue", "title": "接口能力与原方案不一致", "creator": "deepseek", "members": ["codex", "deepseek"], "task_ids": ["demo_api"], "status": "open", "created": now(), "choice": None, "decision_note": "", "options": [{"id": "demo_a", "title": "使用轮询", "detail": "沿用现有接口，保持当前范围。"}, {"id": "demo_b", "title": "增加推送服务", "detail": "扩大范围，补充部署维护。"}], "messages": [
            {"id": "demo_m1", "actor": "deepseek", "body": "现有接口不支持实时推送。可以采用轮询，或增加推送服务，需要一起确认。", "created": now(), "attachments": []},
            {"id": "demo_m2", "actor": "codex", "body": "建议先用轮询完成当前版本。增加推送服务会扩大范围，交给你决定。", "created": now(), "attachments": []},
            {"id": "demo_m3", "actor": "user", "body": "先说明两种方案对交付的影响。", "created": now(), "attachments": []},
            {"id": "demo_m4", "actor": "codex", "body": "轮询可沿用现有接口；新增服务需要补充部署和维护。", "created": now(), "attachments": []},
        ]}]


def export_markdown(project, agents):
    names = {a["id"]: a["name"] for a in agents} | {"user": "我"}
    lines = [f"# {project['title']}", "", "> 演示任务，不代表真实执行。" if project["demo"] else "> 本地协作记录；成员汇报与核验依据分别保留。", "", "## 工作区", project.get("workspace") or "演示任务未绑定文件夹", "", "## 任务状态"]
    if project.get("closed"):
        lines.append(f"已结束（{project.get('closed_at') or '时间未知'}）；保留期 {project.get('retention_days') or 7} 天；群聊与交付记录为只读。")
    else:
        lines.append("进行中。")
    lines += ["", "## 目标", project["goal"], "", "## 分工"]
    for role, label in [("planner", "方案与监督"), ("executor", "执行"), ("reporter", "汇总")]:
        lines.append(f"- {label}：{names[project['assignments'][role]]}")
    lines += ["", "## 工作板块"]
    for t in project["tasks"]:
        if t.get("archived"):
            continue
        lines += [f"### {t['title']}", f"负责人：{names[t['owner']]}；状态：{t['status']}", f"验收条件：{t['acceptance']}", f"成员汇报：{t['evidence'] or '尚未提交'}", f"核验依据：{t['review'] or '尚未核验'}", ""]
    lines += ["## 项目群聊"]
    for m in project.get("chat", []):
        if m.get("archived"):
            continue
        lines += [f"- {names.get(m['actor'], m['actor'])}：{m['body']}"]
        lines += [f"  附件：{f['name']}" for f in m.get("attachments", [])]
    if not project.get("chat"):
        lines.append("尚无项目群聊记录。")
    lines += ["", "## 议题与决策"]
    for i in project["issues"]:
        if i.get("archived"):
            continue
        selected = next((o["title"] for o in i["options"] if o["id"] == i["choice"]), "未选择")
        lines += [f"### {i['title']}", f"状态：{i['status']}；选择：{selected}", i["decision_note"]]
        for m in i["messages"]:
            if m.get("archived"):
                continue
            lines += [f"- {names.get(m['actor'], m['actor'])}：{m['body']}"]
            lines += [f"  附件：{f['name']}" for f in m.get("attachments", [])]
        lines.append("")
    lines += ["## 汇总", project["summary"]["body"] if project["summary"] else "汇总负责人尚未提交。", ""]
    return "\n".join(lines)
