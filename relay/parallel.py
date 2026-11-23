"""Persistent work sessions for user-dispatched execution boards."""

import json
import os
import re
import subprocess
import time
from pathlib import Path

from .domain import Invalid, get, uid


IN_FLIGHT = {"creating", "queued", "running", "uncertain"}
COMMANDS = {"parallel-coordinate", "parallel-work"}
RATE_LIMIT = re.compile(r"\b429\b|rate.limit|too many requests|resource.exhausted", re.I)


def initialize(db):
    db.execute("""CREATE TABLE IF NOT EXISTS parallel_tasks(
        project TEXT, task TEXT, agent TEXT, session TEXT UNIQUE,
        status TEXT NOT NULL, body TEXT NOT NULL, PRIMARY KEY(project,task))""")
    db.execute("""CREATE TABLE IF NOT EXISTS parallel_integrations(
        id TEXT PRIMARY KEY, project TEXT, status TEXT NOT NULL, body TEXT NOT NULL)""")


def git(cwd, *args):
    try:
        result = subprocess.run(
            ["git", "-C", str(cwd), "-c", f"core.hooksPath={os.devnull}",
             "-c", "maintenance.auto=false", "-c", "gc.auto=0", *args],
            capture_output=True, encoding="utf-8", errors="replace", timeout=90,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            env={k: v for k, v in os.environ.items() if k not in {
                "GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR"}},
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise Invalid("无法完成本地 Git 操作，请检查 Git 和工作区。") from exc
    if result.returncode:
        raise Invalid((result.stderr or result.stdout or "Git 操作失败").strip()[-1200:])
    return result.stdout.rstrip("\r\n")


def target(project):
    if not project.get("workspace"):
        raise Invalid("请先指定 Git 项目的工作区。")
    path = Path(project["workspace"]).resolve()
    if path != Path(git(path, "rev-parse", "--show-toplevel")).resolve():
        raise Invalid("并行执行要求项目工作区为 Git 仓库根目录。")
    branch = git(path, "symbolic-ref", "--short", "HEAD")
    head = git(path, "rev-parse", "--verify", "HEAD")
    return path, branch, head


def configure(db, state, project, args):
    enabled, limit = args.get("enabled"), args.get("limit", 2)
    if not isinstance(enabled, bool) or type(limit) is not int or not 1 <= limit <= 4:
        raise Invalid("请选择 1–4 个并行工作会话。")
    if project.get("demo") or project.get("discussion"):
        raise Invalid("请在已立项的真实项目中设置并行执行。")
    executor = get(state["agents"], project["assignments"]["executor"], "执行成员")
    if enabled:
        if executor["app"] not in {"codex", "dsh"}:
            raise Invalid("首版并行执行支持 Codex 和 DeepSeek · DSH。")
        target(project)
    if not enabled and db.execute(
        "SELECT 1 FROM parallel_tasks WHERE project=? AND status IN ('waiting','planning','ready','creating','queued','running','uncertain','rate_limited')",
        (project["id"],),
    ).fetchone():
        raise Invalid("请先处理正在调度的并行板块。")
    project["parallel_execution"] = {"enabled": enabled, "limit": limit}
    return project["parallel_execution"]


def register(db, project, tasks):
    executor = project["assignments"]["executor"]
    boards = [t for t in tasks if t["owner"] == executor]
    if not project.get("parallel_execution", {}).get("enabled") or not boards:
        return
    if not db.execute("SELECT 1 FROM native_bindings WHERE project=? AND agent=?",
                      (project["id"], executor)).fetchone():
        raise Invalid("请先在执行岗位绑定原生主会话，再派发并行板块。")
    workspace, branch, head = target(project)
    for task in boards:
        task["parallel_execution"] = True
        body = {"base": head, "branch": branch, "root": str(workspace),
                "title": task["title"], "detail": "等待执行主会话安排"}
        db.execute("INSERT INTO parallel_tasks VALUES(?,?,?,NULL,'waiting',?)",
                   (project["id"], task["id"], executor, json.dumps(body, ensure_ascii=False)))


def entries(db, project=None):
    query = "SELECT project,task,agent,session,status,body FROM parallel_tasks"
    rows = db.execute(query + " WHERE project=? ORDER BY rowid", (project,)) if project else db.execute(query + " ORDER BY rowid")
    return [dict(project=p, task=t, agent=a, session=s, status=status, **json.loads(body))
            for p, t, a, s, status, body in rows]


def update(db, entry, status, **fields):
    data = {k: v for k, v in entry.items() if k not in {"project", "task", "agent", "session", "status"}}
    data.update(fields)
    db.execute("UPDATE parallel_tasks SET status=?,body=? WHERE project=? AND task=?",
               (status, json.dumps(data, ensure_ascii=False), entry["project"], entry["task"]))


def queue(db, project, agent, session, kind, **body):
    job = uid("parallel")
    db.execute("INSERT INTO native_jobs VALUES(?,?,?,?,NULL,'queued',?,?)",
               (job, project, agent, session, json.dumps(dict(kind=kind, **body), ensure_ascii=False), time.time()))
    return job


def valid(project, agent, entry):
    return project and project["assignments"]["executor"] == agent and any(
        task["id"] == entry["task"] and task["owner"] == agent and task["dispatched"]
        and not task.get("archived") and task["status"] == "queued" for task in project["tasks"])


def worktree(store, entry):
    root = Path(entry["root"]).resolve()
    registered = store.path.parent.resolve() / "parallel-worktrees" / entry["project"]
    registered.mkdir(parents=True, exist_ok=True)
    path = registered / entry["task"]
    branch = f"stage-relay/{entry['project']}/{entry['task']}"
    if path.exists():
        # After a crash the Git worktree may already exist, but never adopt a
        # folder that belongs to another checkout or another branch.
        if (path.is_symlink() or
                Path(git(path, "rev-parse", "--path-format=absolute", "--git-common-dir")).resolve()
                != Path(git(root, "rev-parse", "--path-format=absolute", "--git-common-dir")).resolve()
                or git(path, "symbolic-ref", "--short", "HEAD") != branch):
            raise Invalid("板块工作目录已被占用。")
    else:
        git(root, "worktree", "add", "-b", branch, str(path), entry["base"])
    return str(path), branch


def work_job(db, entry, task, session):
    prompt = (f"Stage Relay 并行开发工作板块 {task['id']}\n"
              f"板块：{task['title']}\n验收条件：{task['acceptance']}\n"
              f"你的工作目录：{entry['workspace']}\n"
              "仅在本板块 worktree 内修改代码，运行相关检查并在当前分支提交。"
              "不要调用 relay_report 修改板块状态，不要合入项目分支或安排其他成员。"
              '最终回复附一行 STAGE_RELAY_RESULT {"status":"review","evidence":"改动与测试结果"}；'
              '遇到阻碍使用 {"status":"blocked","evidence":"阻碍说明"}。')
    if task.get("review"):
        prompt += "\n返修要求：" + task["review"]
    if entry.get("instruction"):
        prompt += "\n用户补充指令：" + entry["instruction"]
    job = queue(db, entry["project"], entry["agent"], session, "parallel-work",
                task_id=entry["task"], workspace=entry["workspace"], prompt=prompt)
    update(db, entry, "queued", job=job, detail="等待原生会话接收")


def schedule(store, db, project, agent, main, capability):
    if not capability or not project.get("parallel_execution", {}).get("enabled"):
        return
    if project["assignments"]["executor"] != agent or project["paused"] or project.get("closed"):
        return
    tasks = {task["id"]: task for task in project["tasks"]}
    workers = entries(db, project["id"])
    cooldown = any(w["status"] == "rate_limited" and w.get("retry_at", 0) > time.time() for w in workers)
    for worker in workers:
        task = tasks.get(worker["task"])
        if worker["status"] in {"review", "awaiting_merge"} and task and task["status"] == "queued":
            update(db, worker, "waiting", detail="等待主会话安排返修")
            worker["status"] = "waiting"
    slots = project["parallel_execution"]["limit"] - sum(w["status"] in IN_FLIGHT for w in workers)
    ready = sorted((w for w in workers if (
        w["status"] == "ready" or w["status"] == "rate_limited" and w.get("retry_at", 0) <= time.time()
    ) and valid(project, agent, w)), key=lambda w: w.get("order", 0))
    for worker in ready[:max(0, slots if not cooldown else 0)]:
        try:
            if worker["session"]:
                work_job(db, worker, tasks[worker["task"]], worker["session"])
                continue
            workspace, worker_branch = worktree(store, worker)
            job = queue(db, project["id"], agent, "", "create-session", parallel_task=worker["task"],
                        main=main, workspace=workspace, title=worker["title"])
            update(db, worker, "creating", job=job, workspace=workspace, worker_branch=worker_branch,
                   detail="正在创建原生工作会话")
        except Invalid as error:
            update(db, worker, "blocked", detail=str(error), notified=False)

    if db.execute("""SELECT 1 FROM native_jobs WHERE project=? AND agent=?
          AND json_extract(body,'$.kind')='parallel-coordinate' AND status IN ('queued','leased')""",
          (project["id"], agent)).fetchone():
        return
    if any(w["status"] == "planning" for w in workers):
        return
    finished = [w for w in workers if w["status"] in {"review", "blocked", "uncertain"} and not w.get("notified")]
    waiting = [w for w in workers if (w["status"] == "waiting"
               or w["status"] == "blocked" and w.get("deferred") and finished)
               and valid(project, agent, w)]
    if not waiting and not finished:
        return
    task_ids = [w["task"] for w in waiting]
    overview = [dict(id=w["task"], title=w["title"], status="waiting" if w in waiting else w["status"], detail=w["detail"],
                     commit=w.get("commit"), evidence=w.get("evidence")) for w in waiting + finished]
    prompt = ("你是执行岗位的主会话。按用户已派发的板块安排并行工作，说明阻碍、测试结果和建议合入顺序。"
              "只安排 waiting 板块，独立板块可同时进行，存在依赖的板块留待后续。"
              "不要直接修改项目或合入代码。可通过项目群聊向用户报告。"
              '最终回复附独立一行 STAGE_RELAY_RESULT {"start":["板块ID"],"summary":"进展与顺序"}。\n'
              + json.dumps(overview, ensure_ascii=False))
    job = queue(db, project["id"], agent, main, "parallel-coordinate", tasks=task_ids, prompt=prompt)
    for worker in waiting:
        update(db, worker, "planning", coordination=job)
    for worker in finished:
        update(db, worker, worker["status"], notified=True)


def launch_allowed(db, project, agent, session, body):
    if not project or project.get("closed") or project["paused"] or project["assignments"]["executor"] != agent:
        return False
    if body["kind"] == "parallel-coordinate":
        return bool(db.execute("SELECT 1 FROM native_bindings WHERE project=? AND agent=? AND session=?",
                               (project["id"], agent, session)).fetchone())
    task_id = body.get("parallel_task") or body.get("task_id")
    entry = next((w for w in entries(db, project["id"]) if w["task"] == task_id), None)
    if not entry or not valid(project, agent, entry):
        return False
    if body.get("parallel_task"):
        return entry["status"] == "creating" and bool(db.execute(
            "SELECT 1 FROM native_bindings WHERE project=? AND agent=? AND session=?",
            (project["id"], agent, body["main"])).fetchone())
    return entry["status"] == "queued" and entry["session"] == session


def record_created(db, store, state, job, agent, project_id, body, session):
    project = next((p for p in state["projects"] if p["id"] == project_id), None)
    entry = next((w for w in entries(db, project_id) if w["task"] == body["parallel_task"]), None)
    main = db.execute("SELECT session FROM native_bindings WHERE project=? AND agent=?", (project_id, agent)).fetchone()
    if entry and entry["session"] == session:
        return {"session": session, "bound": entry["status"] not in {"blocked", "closed"}}
    if not entry or entry.get("job") != job or entry["session"]:
        raise Invalid("工作会话创建授权已变更。")
    if db.execute("SELECT 1 FROM native_bindings WHERE session=? UNION ALL SELECT 1 FROM parallel_tasks WHERE session=?",
                  (session, session)).fetchone():
        raise Invalid("原生应用返回了已绑定的会话。")
    retained = not valid(project, agent, entry) or project.get("closed") or not main or main[0] != body["main"]
    db.execute("UPDATE parallel_tasks SET session=? WHERE project=? AND task=?",
               (session, project_id, entry["task"]))
    db.execute("INSERT INTO native_resources VALUES(?,?,?,?,?,?,?,?,?,?)",
               (uid("resource"), project_id, agent, session, "panel-created", body["main"],
                time.time(), time.time(), "active", "并行板块工作会话"))
    if retained:
        update(db, entry, "blocked", detail="授权已变更，保留已创建会话", notified=False)
    elif project["paused"]:
        update(db, entry, "ready", detail="已创建工作会话，等待恢复项目")
    else:
        work_job(db, entry, get(project["tasks"], entry["task"], "工作板块"), session)
    db.execute("UPDATE native_jobs SET status='delivered',updated=? WHERE id=?", (time.time(), job))
    return {"session": session, "bound": not retained}


def parse_result(text):
    line = next((line for line in reversed(text.splitlines()) if line.startswith("STAGE_RELAY_RESULT ")), "")
    try:
        value = json.loads(line.removeprefix("STAGE_RELAY_RESULT "))
    except ValueError:
        return {}
    return value if isinstance(value, dict) else {}


def job_receipt(db, job, project, body, status, detail):
    if body.get("kind") == "parallel-coordinate" and status != "delivered":
        for entry in entries(db, project):
            if entry.get("coordination") == job and entry["status"] == "planning":
                update(db, entry, "uncertain" if status == "uncertain" else "blocked",
                       detail=detail, notified=True)
        return
    task_id = body.get("parallel_task") or (body.get("task_id") if body.get("kind") == "parallel-work" else None)
    if not task_id:
        return
    entry = next((w for w in entries(db, project) if w["task"] == task_id and w.get("job") == job), None)
    if entry:
        if status == "delivered":
            update(db, entry, "running", detail="原生工作会话已接收", rate_attempts=0)
        elif status == "failed" and RATE_LIMIT.search(detail):
            attempts = entry.get("rate_attempts", 0) + 1
            update(db, entry, "rate_limited" if attempts < 3 else "blocked",
                   rate_attempts=attempts, retry_at=time.time() + 60 * attempts,
                   detail=detail, notified=False)
        else:
            update(db, entry, "uncertain" if status == "uncertain" else "blocked", detail=detail, notified=False)


def expired_receipts(db, cutoff, agent=None):
    sql = """SELECT id,project,body FROM native_jobs WHERE status='leased' AND updated<?
        AND (json_extract(body,'$.kind') IN ('parallel-work','parallel-coordinate')
             OR json_extract(body,'$.parallel_task') IS NOT NULL)"""
    rows = db.execute(sql + " AND agent=?", (cutoff, agent)) if agent else db.execute(sql, (cutoff,))
    for job, project, raw in rows.fetchall():
        job_receipt(db, job, project, json.loads(raw), "uncertain", "未收到原生接收确认，请核对会话后再续跑")


def reconcile_turns(db, agent, sessions):
    idle = {s["id"] for s in sessions if s.get("status") == "idle"}
    if not idle:
        return
    for job, project, session, raw in db.execute("""SELECT id,project,session,body FROM native_jobs
          WHERE agent=? AND status='delivered' AND updated<? AND json_extract(body,'$.finished') IS NULL
          AND json_extract(body,'$.kind') IN ('parallel-work','parallel-coordinate')""",
          (agent, time.time() - 45)).fetchall():
        if session in idle:
            body = json.loads(raw)
            job_receipt(db, job, project, body, "uncertain", "原生会话已空闲，尚无完整结束回执")
            body["finished"] = True
            db.execute("UPDATE native_jobs SET body=? WHERE id=?", (json.dumps(body, ensure_ascii=False), job))


def observed(db, store, agent, session, seq, event):
    if event["type"] not in {"turn/start", "turn/end"}:
        return
    data = event.get("data", {})
    rows = db.execute("""SELECT id,project,body FROM native_jobs WHERE agent=? AND session=?
          AND status='delivered' AND json_extract(body,'$.kind') IN ('parallel-work','parallel-coordinate')
          ORDER BY updated DESC LIMIT 1""", (agent, session)).fetchone()
    if not rows:
        return
    job, project_id, raw = rows
    body = json.loads(raw)
    if body.get("finished") or seq <= body.get("activity_floor", 0):
        return
    expected_turn = body.get("result", {}).get("turn_id")
    if expected_turn and data.get("turnId") != expected_turn:
        return
    if event["type"] == "turn/start":
        if "start_seq" not in body:
            body["start_seq"] = seq
            if data.get("turnId"):
                body["observed_turn"] = data["turnId"]
            db.execute("UPDATE native_jobs SET body=? WHERE id=?", (json.dumps(body, ensure_ascii=False), job))
        return
    if not body.get("start_seq") or seq <= body["start_seq"] or (
        body.get("observed_turn") and data.get("turnId") != body["observed_turn"]
    ):
        return
    reason = data.get("reason", {})
    complete = reason.get("kind") == "completed"
    messages = db.execute("""SELECT body FROM native_activity WHERE agent=? AND session=?
          AND seq>? AND seq<? AND json_extract(body,'$.type')='assistant/message' ORDER BY seq DESC""",
          (agent, session, body["start_seq"], seq))
    result = next((value for raw, in messages if (value := parse_result(json.loads(raw)["data"].get("text", "")))), {})
    state = store._state(db.execute("SELECT body FROM workspace WHERE id=1").fetchone()[0])
    project = next((p for p in state["projects"] if p["id"] == project_id), None)
    workers = entries(db, project_id)
    if body["kind"] == "parallel-coordinate":
        picks = result.get("start")
        summary = str(result.get("summary", ""))[:4000]
        if complete and summary and project and not project.get("closed"):
            project["parallel_summary"] = summary
            db.execute("UPDATE workspace SET body=? WHERE id=1", (json.dumps(state, ensure_ascii=False),))
        for worker in workers:
            if worker.get("coordination") == job and worker["status"] == "planning":
                allowed = (complete and isinstance(picks, list) and worker["task"] in picks
                           and launch_allowed(db, project, agent, session, body) and valid(project, agent, worker))
                # The list is ordered by the coordinator, not by the SQL row.
                update(db, worker, "ready" if allowed else "blocked", order=picks.index(worker["task"]) if allowed else 0,
                       detail="主会话已安排" if allowed else "主会话暂未安排，可请它重新检查",
                       deferred=complete and isinstance(picks, list) and not allowed, notified=True)
    else:
        worker = next((w for w in workers if w.get("job") == job and w["status"] == "running"), None)
        if worker:
            finish_worker(db, store, state, project, worker, result if complete else {}, reason)
    body["finished"] = True
    db.execute("UPDATE native_jobs SET body=? WHERE id=?", (json.dumps(body, ensure_ascii=False), job))


def finish_worker(db, store, state, project, worker, result, reason):
    detail = str(result.get("evidence") or reason.get("error") or "原生会话结束，等待核对执行结果")[:9000]
    if valid(project, worker["agent"], worker) and project["paused"] and not project.get("closed") and reason.get("kind") in {
        "interrupted", "cancelled", "canceled", "user", "aborted",
    }:
        update(db, worker, "waiting", detail="本轮已停止，项目恢复后可续跑")
        return
    if not valid(project, worker["agent"], worker) or project.get("closed") or project["paused"]:
        update(db, worker, "blocked", detail=detail, notified=False)
        return
    if result.get("status") != "review":
        update(db, worker, "blocked", detail=detail, notified=False)
        return
    try:
        workspace = worker["workspace"]
        if git(workspace, "symbolic-ref", "--short", "HEAD") != worker["worker_branch"]:
            raise Invalid("工作会话已切换分支。")
        commit = git(workspace, "rev-parse", "HEAD")
        if (commit == worker["base"] or git(workspace, "status", "--porcelain")
                or not git(workspace, "diff", "--name-only", worker["base"], commit)):
            raise Invalid("请提交本板块变更并整理工作目录后再提交核验。")
        git(workspace, "merge-base", "--is-ancestor", worker["base"], commit)
        evidence = f"{detail}\n\n工作会话提交 {commit}\n工作目录 {workspace}"
        store._apply(db, state, "report", {"project_id": project["id"], "task_id": worker["task"],
                     "status": "review", "evidence": evidence}, worker["agent"], native_worker=True)
    except Invalid as error:
        update(db, worker, "blocked", detail=str(error), notified=False)
        return
    db.execute("UPDATE workspace SET body=? WHERE id=1", (json.dumps(state, ensure_ascii=False),))
    update(db, worker, "review", commit=commit, evidence=detail, detail="已提交核验", notified=False)


def integrations(db):
    return [dict(id=i, project=p, status=s, **json.loads(b)) for i,p,s,b in db.execute(
        "SELECT id,project,status,body FROM parallel_integrations ORDER BY rowid DESC")]


def control(store, action, args):
    with store.connect() as db:
        db.execute("BEGIN IMMEDIATE")
        state = store._state(db.execute("SELECT body FROM workspace WHERE id=1").fetchone()[0])
        project = get(state["projects"], args.get("project_id"), "项目")
        if project.get("closed") or project.get("paused") or project.get("demo"):
            raise Invalid("请先打开并恢复此项目。")
        if action == "retry":
            entry = get([dict(w, id=w["task"]) for w in entries(db, project["id"])],
                        args.get("task_id"), "并行板块")
            if not valid(project, entry["agent"], entry) or entry["status"] not in {"blocked", "uncertain"}:
                raise Invalid("此板块当前不能重试。")
            if entry["status"] == "uncertain" and (args.get("confirmed_idle") is not True or not entry["session"]):
                raise Invalid("请先核对原生会话是否启动。创建结果未知时须保留原记录。")
            if entry["session"]:
                host = db.execute("SELECT body,seen FROM native_hosts WHERE agent=?", (entry["agent"],)).fetchone()
                if not host or time.time() - host[1] >= 15 or any(
                    s["id"] == entry["session"] and s.get("status") != "idle" for s in json.loads(host[0])["sessions"]
                ):
                    raise Invalid("请等原生工作会话在线并空闲后再试。")
            note = args.get("note") or ""
            if not isinstance(note, str) or len(note) > 3000:
                raise Invalid("续跑指令最多 3000 字。")
            update(db, entry, "waiting", detail="等待主会话重新安排", instruction=note, notified=True)
            return {"status": "waiting"}
        if action == "prepare":
            return prepare_integration(db, store, project, args.get("task_ids"))
        if action == "apply" and args.get("confirm") is True:
            return apply_integration(db, project, args.get("candidate_id"))
        raise Invalid("请先核对合入候选并明确确认。")


def approved_workers(db, project, task_ids):
    if not isinstance(task_ids, list) or not task_ids or any(not isinstance(t, str) for t in task_ids):
        raise Invalid("请选择已核验的并行板块。")
    if len(set(task_ids)) != len(task_ids):
        raise Invalid("每个板块只能合入一次。")
    workers = {w["task"]: w for w in entries(db, project["id"])}
    for task_id in task_ids:
        task = get(project["tasks"], task_id, "工作板块")
        worker = workers.get(task_id, {})
        if task["status"] != "done" or task.get("archived") or worker.get("status") != "review" or not worker.get("commit"):
            raise Invalid("仅可合入已核验且尚未合入的并行板块。")
    return [workers[t] for t in task_ids]


def prepare_integration(db, store, project, task_ids):
    workers = approved_workers(db, project, task_ids)
    root, branch, base = target(project)
    if git(root, "status", "--porcelain"):
        raise Invalid("项目工作区有未提交改动，暂不能准备合入。")
    key = uid("integration")
    folder = store.path.parent.resolve() / "parallel-integrations" / project["id"] / key
    folder.parent.mkdir(parents=True, exist_ok=True)
    body = dict(root=str(root), branch=branch, base=base, workspace=str(folder),
                tasks=[{"id": w["task"], "title": w["title"], "commit": w["commit"]} for w in workers])
    status = "ready"
    try:
        git(root, "worktree", "add", "--detach", str(folder), base)
        for worker in workers:
            if worker["root"] != str(root) or worker["branch"] != branch:
                raise Invalid("板块的原目标仓库或分支已变更。")
            span = f"{worker['base']}..{worker['commit']}"
            if git(root, "rev-list", "--merges", span):
                raise Invalid("板块包含合并提交，请在工作会话整理成线性提交。")
            commits = git(root, "rev-list", "--reverse", span).splitlines()
            git(folder, "-c", "user.name=Stage Relay", "-c", "user.email=stage-relay@localhost",
                "cherry-pick", *commits)
        body["head"] = git(folder, "rev-parse", "HEAD")
        body["diff"] = git(folder, "diff", "--stat", base, "HEAD")[:12000]
    except Invalid as error:
        status = "blocked"
        body["detail"] = str(error)
    db.execute("INSERT INTO parallel_integrations VALUES(?,?,?,?)",
               (key, project["id"], status, json.dumps(body, ensure_ascii=False)))
    return dict(id=key, status=status, **body)


def apply_integration(db, project, candidate):
    row = db.execute("SELECT status,body FROM parallel_integrations WHERE project=? AND id=?",
                     (project["id"], candidate)).fetchone()
    if not row or row[0] not in {"ready", "applied"}:
        raise Invalid("合入候选无效，请重新准备。")
    if row[0] == "applied":
        return {"id": candidate, "status": "applied"}
    body = json.loads(row[1])
    workers = approved_workers(db, project, [t["id"] for t in body["tasks"]])
    if [w["commit"] for w in workers] != [t["commit"] for t in body["tasks"]]:
        raise Invalid("板块提交已变更，请重新准备候选。")
    root, branch, head = target(project)
    if (str(root) != body["root"] or branch != body["branch"]
            or head not in {body["base"], body["head"]} or git(root, "status", "--porcelain")):
        raise Invalid("项目分支或工作区已变更，请重新准备合入候选。")
    if git(body["workspace"], "rev-parse", "HEAD") != body["head"]:
        raise Invalid("合入候选内容已变更，请重新准备。")
    if head != body["head"]:
        # Refuse a stale target before touching the checked-out project.
        git(root, "merge", "--ff-only", body["head"])
    for worker in workers:
        update(db, worker, "integrated", detail="用户已确认合入项目分支")
    db.execute("UPDATE parallel_integrations SET status='applied' WHERE id=?", (candidate,))
    return {"id": candidate, "status": "applied", "commit": body["head"]}
