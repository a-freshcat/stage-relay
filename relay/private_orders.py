"""DSH-only work orders. Never join the worker to a project or send a project brief."""
import json
import os
from pathlib import Path
import queue
import tempfile
import threading
import time

from . import agy, antigravity, desktop_queue
from .codex import NativeRPC, codex_models, validate_codex_model
from .domain import Invalid, uid
from .order_file import file_suggestions, relative_name
from .private_scope import atomic_task, inspect_task, worker_text
from .order_media import NativeGrant

INSTRUCTION = """只处理下面的独立工单。转述、问答和连通测试按要求简短回复，例如要求只回 OK 就只回 OK。
代码工单请在回复中交付完整代码或补丁、验收方法，或提出必要的接口问题。
只使用工单中给出的材料。禁止查找原工程、读取其他目录、使用协作工具、转派、联网或改动外部文件。
临时目录不会交付，代码必须写入回复。"""


def mark_reviewed(db, binding, order, version):
    """Record manual verification without inventing a reply or dispatching any work."""
    if type(version) is not int:
        raise Invalid("请刷新后核对本轮工单。")
    row = db.execute("SELECT status FROM private_orders WHERE binding=? AND id=? AND version=?",
                     (binding,order,version)).fetchone()
    if row and row[0]=="reviewed":
        return {"saved":True,"status":"reviewed"}
    if not row or row[0]!="uncertain":
        raise Invalid("仅可标记当前待核实的工单，请刷新后核对。")
    if db.execute("SELECT 1 FROM private_requests WHERE binding=? AND ticket=? AND pending IS NOT NULL",
                  (binding,order)).fetchone():
        raise Invalid("请先处理待确认的派发，避免重复执行。")
    db.execute("""UPDATE private_orders SET status='reviewed',notified=1,
                  history=json_set(history,'$[#-1].manualReviewedAt',?)
                  WHERE binding=? AND id=? AND version=? AND status='uncertain'""",
               (int(time.time()),binding,order,version))
    return {"saved":True,"status":"reviewed"}


class PrivateDesk:
    def __init__(self, panel):
        self.panel = panel
        self.store = panel.store
        self.stop = threading.Event()
        self.lock = threading.Lock()
        self.active = {}
        self._ag_busy = set()
        with self.store.connect() as db:
            db.execute("CREATE TABLE IF NOT EXISTS private_codex_defaults(binding TEXT PRIMARY KEY, selection TEXT)")
            db.execute("CREATE TABLE IF NOT EXISTS private_ag_defaults(binding TEXT PRIMARY KEY, model TEXT)")
            db.execute("CREATE TABLE IF NOT EXISTS private_ag_labels(model TEXT PRIMARY KEY, label TEXT)")
            db.execute("""CREATE TABLE IF NOT EXISTS private_handoffs(
                ticket TEXT, version INTEGER, worker TEXT, history TEXT, PRIMARY KEY(ticket,version))""")
            db.execute("""CREATE TABLE IF NOT EXISTS private_orders(
                id TEXT PRIMARY KEY, binding TEXT, version INTEGER, worker TEXT,
                status TEXT, history TEXT, request TEXT UNIQUE, notified INTEGER DEFAULT 0)""")
            db.execute("CREATE TABLE IF NOT EXISTS private_requests(request TEXT PRIMARY KEY, binding TEXT, ticket TEXT, pending TEXT)")
            # Supervisor-only metadata (demand group & step label). Stored outside
            # private_orders.history and NEVER forwarded to worker prompts.
            db.execute("""CREATE TABLE IF NOT EXISTS private_order_meta(
                ticket TEXT PRIMARY KEY, binding TEXT NOT NULL,
                group_name TEXT DEFAULT '', step_label TEXT DEFAULT '', updated REAL DEFAULT 0)""")
            db.execute("UPDATE private_orders SET status='uncertain' WHERE status='running'")

    def _notify(self):
        notify = getattr(self.panel, 'notify_change', None)
        if callable(notify):
            notify()

    @staticmethod
    def _clean_meta_field(value, label, limit):
        if value is None:
            return None
        if not isinstance(value, str):
            raise Invalid(f"{label}必须是文本。")
        cleaned = " ".join(value.strip().split())
        if len(cleaned) > limit:
            raise Invalid(f"{label}不能超过 {limit} 字。")
        return cleaned

    @classmethod
    def _save_meta(cls, db, binding, ticket, group_name=None, step_label=None):
        g = cls._clean_meta_field(group_name, "需求分组", 60)
        s = cls._clean_meta_field(step_label, "步骤标记", 24)
        if g is None and s is None:
            return
        cur = db.execute("SELECT group_name, step_label FROM private_order_meta WHERE ticket=? AND binding=?",
                         (ticket, binding)).fetchone()
        new_g = cur[0] if (g is None and cur) else (g or "")
        new_s = cur[1] if (s is None and cur) else (s or "")
        if not new_g and not new_s:
            db.execute("DELETE FROM private_order_meta WHERE ticket=? AND binding=?", (ticket, binding))
        else:
            db.execute("INSERT OR REPLACE INTO private_order_meta VALUES(?,?,?,?,?)",
                       (ticket, binding, new_g, new_s, time.time()))

    @staticmethod
    def _round_summaries(prior_rows, current_version, current_worker, current_status, current_history, labels):
        rounds = []
        for version, worker, raw in prior_rows:
            try:
                hist = json.loads(raw or "[]")
            except ValueError:
                hist = []
            for idx, item in enumerate(hist):
                res = item.get("result") or ""
                model = item.get("model") or (item.get("codex") or {}).get("selection", {}).get("model") or (item.get("codex") or {}).get("model") or ""
                rounds.append({
                    "version": version, "turn": idx + 1, "worker": worker, "status": "handed_off",
                    "handoff": True, "task": item.get("task", ""),
                    "resultPreview": res[:240], "hasMoreResult": len(res) > 240,
                    "model": model, "modelLabel": labels.get(model, model) if worker == "antigravity" else model,
                    "file": item.get("file") or "", "access": item.get("access") or "",
                    "sentAt": item.get("sentAt"), "answeredAt": item.get("answeredAt"),
                    "manualReviewedAt": item.get("manualReviewedAt"),
                    "artifactsCount": len(item.get("artifacts") or []),
                })
        total = len(current_history)
        for idx, item in enumerate(current_history):
            res = item.get("result") or ""
            is_last = idx == total - 1
            model = item.get("model") or (item.get("codex") or {}).get("selection", {}).get("model") or (item.get("codex") or {}).get("model") or ""
            rounds.append({
                "version": current_version, "turn": idx + 1, "worker": current_worker,
                "status": current_status if is_last else "answered",
                "handoff": False, "task": item.get("task", ""),
                "resultPreview": res[:240], "hasMoreResult": len(res) > 240,
                "model": model, "modelLabel": labels.get(model, model) if current_worker == "antigravity" else model,
                "file": item.get("file") or "", "access": item.get("access") or "",
                "sentAt": item.get("sentAt"), "answeredAt": item.get("answeredAt"),
                "manualReviewedAt": item.get("manualReviewedAt"),
                "artifactsCount": len(item.get("artifacts") or []),
            })
        return rounds

    def snapshot(self, binding_filter=None):
        with self.store.connect() as db:
            result = []
            labels = dict(db.execute('SELECT model,label FROM private_ag_labels'))
            for session, name, binding, cwd in db.execute("SELECT session,name,binding,cwd FROM private_desks"):
                if binding_filter and binding != binding_filter:
                    continue
                meta_map = {
                    t: (g or "", s or "")
                    for t, g, s in db.execute(
                        "SELECT ticket, group_name, step_label FROM private_order_meta WHERE binding=?",
                        (binding,),
                    )
                }
                prior_map = {}
                for t, v, w, h in db.execute(
                    "SELECT ticket, version, worker, history FROM private_handoffs ORDER BY version"
                ):
                    prior_map.setdefault(t, []).append((v, w, h))
                orders = []
                for i, v, w, s, raw_hist in db.execute("""SELECT id,version,worker,status,history
                          FROM private_orders
                          WHERE binding=? AND status!='closed' ORDER BY rowid DESC""", (binding,)):
                    try:
                        hist = json.loads(raw_hist or "[]")
                    except ValueError:
                        hist = []
                    first = hist[0] if hist else {}
                    title = (first.get("task") or "")[:90]
                    meta_codex = first.get("codex") or {}
                    model = first.get("model") or ""
                    grp, step = meta_map.get(i, ("", ""))
                    rounds = self._round_summaries(prior_map.get(i, []), v, w, s, hist, labels)
                    orders.append(dict(
                        id=i, version=v, worker=w, status=s, title=title, codex=meta_codex, model=model,
                        group=grp, step=step, rounds=rounds,
                        hasArtifacts=any(r["artifactsCount"] > 0 for r in rounds),
                    ))
                pending = [json.loads(raw) for raw, in db.execute(
                    'SELECT pending FROM private_requests WHERE binding=? AND pending IS NOT NULL', (binding,))]
                for draft in pending:
                    draft.update(file_suggestions(draft['task'], cwd))
                    check = inspect_task(draft['task'], cwd)
                    draft['privacyCheck'] = check
                    if not check['ok']:
                        draft['privacyBlocked'] = True
                    else:
                        draft.pop('privacyBlocked', None)
                    grp, step = meta_map.get(draft['id'], ("", ""))
                    if grp or 'group' not in draft:
                        draft['group'] = grp
                    if step or 'step' not in draft:
                        draft['step'] = step
                for item in pending + orders:
                    if item['worker'] == 'antigravity':
                        item['modelLabel'] = labels.get(item['model'], item['model'])
                ag_default = self._ag_default(db, binding)
                result.append(dict(session=session, name=name, binding=binding, workspace=cwd, orders=orders, pending=pending,
                                   codexDefault=self._default(db, binding), agDefault=ag_default,
                                   agDefaultLabel=labels.get(ag_default, ag_default), agyEnabled=False))
            return result

    @staticmethod
    def _default(db, binding):
        row = db.execute('SELECT selection FROM private_codex_defaults WHERE binding=?', (binding,)).fetchone()
        return json.loads(row[0]) if row else {}

    @staticmethod
    def _ag_default(db, binding):
        row = db.execute('SELECT model FROM private_ag_defaults WHERE binding=?', (binding,)).fetchone()
        return row[0] if row and row[0] != desktop_queue.MODEL and not row[0].startswith(agy.PREFIX) else ''

    def _ag_catalog(self, cli_only=False):
        if cli_only:
            raise Invalid('agy 备用入口已关闭。')
        models = []
        if desktop_queue.enabled():
            models = desktop_queue.exact_choices()
            if not models:
                raise Invalid('Antigravity 桌面没有已校验的模型，不会使用项目默认模型。')
        elif (self.store.path.parent / 'desktop-pairing.json').exists():
            raise Invalid('Antigravity 桌面配对已失效，不会改走旧入口。')
        else:
            loop = self.panel.antigravity_loop
            if loop:
                try:
                    models = [m for m in loop.connect().models()
                              if not loop.model_refusal(None, selected=m['model'])]
                except (Invalid, OSError):
                    pass
        if not models:
            raise Invalid('Antigravity 当前没有可用的授权模型。')
        with self.store.connect() as db:
            db.executemany('INSERT OR REPLACE INTO private_ag_labels VALUES(?,?)',
                           [(m['model'], m['label']) for m in models if m.get('label')])
        return models

    def _check_ag(self, model):
        if not model:
            raise Invalid('请选择 Antigravity 当前可用的模型。')
        models = self._ag_catalog(cli_only=True) if model.startswith(agy.PREFIX) else self._ag_catalog()
        if not any(m['model'] == model for m in models):
            raise Invalid('请选择 Antigravity 当前可用的模型。')

    def _catalog(self):
        manager = self.panel.codex
        with manager.lock:
            host = manager.hosts.get('codex')
        if host and host.snapshot()['connected']:
            return codex_models(host.rpc)
        if not manager.enabled:
            raise Invalid('当前环境无法读取本机 Codex。')
        rpc = NativeRPC(data_dir=self.store.path.parent)
        try:
            return codex_models(rpc)
        finally:
            rpc.close()

    def _configure(self, args):
        is_ag = args['operation'] == 'ag-settings'
        selection = args['selection']
        if not isinstance(selection, dict):
            raise Invalid('请选择原生模型。')
        if is_ag:
            model = selection.get('model', '')
            if model or 'request' in args:
                self._check_ag(model)
        elif selection:
            validate_codex_model(self._catalog(), selection)
            selection = {key: selection[key] for key in ('model', 'reasoningEffort') if selection.get(key)}
        binding = args['binding']
        with self.store.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            if not db.execute('SELECT 1 FROM private_desks WHERE binding=?', (binding,)).fetchone():
                raise Invalid('主管绑定已变更。')
            if is_ag and 'request' in args:
                changed = db.execute("""UPDATE private_requests SET pending=json_set(pending,'$.model',?)
                    WHERE binding=? AND request=? AND json_extract(pending,'$.worker')='antigravity'""",
                    (model, binding, args['request']))
                if not changed.rowcount:
                    raise Invalid('此工单已处理，请刷新。')
            elif is_ag:
                db.execute('INSERT OR REPLACE INTO private_ag_defaults VALUES(?,?)', (binding, model))
            elif 'request' in args:
                changed = db.execute("""UPDATE private_requests SET pending=json_set(pending,'$.selection',json(?))
                    WHERE binding=? AND request=? AND json_extract(pending,'$.worker')='codex'""",
                    (json.dumps(selection), binding, args['request']))
                if not changed.rowcount:
                    raise Invalid('此工单已处理，请刷新。')
            else:
                db.execute('INSERT OR REPLACE INTO private_codex_defaults VALUES(?,?)',
                           (binding, json.dumps(selection)))
        return {'saved': True}

    _validate_task = staticmethod(atomic_task)

    def _handoff(self, args):
        """Prepare a new approval. The current worker owns the ticket until approval."""
        binding, order = args['binding'], args['id']
        with self.lock, self.store.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            desk = db.execute('SELECT cwd FROM private_desks WHERE binding=?', (binding,)).fetchone()
            if not desk:
                raise Invalid('主管绑定已变更。')
            task = self._validate_task(args['task'], desk[0])
            pending = db.execute("""SELECT request,pending FROM private_requests
                WHERE binding=? AND ticket=? AND pending IS NOT NULL""", (binding, order)).fetchone()
            if pending:
                if pending[0] != args.get('request'):
                    raise Invalid('已有其他待确认方案，请刷新工单。')
                draft = json.loads(pending[1])
                version, worker, operation = draft['version'], draft['worker'], draft['operation']
                db.execute('UPDATE private_requests SET pending=NULL WHERE request=?', (pending[0],))
            else:
                current = db.execute("""SELECT version,worker FROM private_orders
                    WHERE binding=? AND id=? AND status NOT IN ('closed','reviewed')""", (binding, order)).fetchone()
                if not current or args.get('request') or current[0] != args['version']:
                    raise Invalid('工单已更新，请刷新后重新选择。')
                version, worker, operation = current[0]+1, current[1], 'replace'
            target = args['worker']
            if target not in ('codex', 'antigravity') or target == worker:
                raise Invalid('请选择不同的执行者。')
            request = uid('transfer')
            draft = dict(id=order, version=version, worker=target, request=request, operation=operation,
                         task=task, model=self._ag_default(db, binding) if target=='antigravity' else '')
            db.execute('INSERT INTO private_requests VALUES(?,?,?,?)',
                       (request, binding, order, json.dumps(draft)))
        return {'status':'pending', 'request':request}

    def _retry(self, args):
        """Create a fresh approval, never replay a failed or uncertain turn."""
        binding, order = args["binding"], args["id"]
        with self.lock, self.store.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("""SELECT o.version,o.worker,o.status,o.history,d.cwd
                FROM private_orders o JOIN private_desks d ON d.binding=o.binding
                WHERE o.binding=? AND o.id=?""", (binding, order)).fetchone()
            if not row or row[0] != args.get("version") or row[2] != "uncertain":
                raise Invalid("只有当前执行未完成的工单可以重新发送。请刷新后核对。")
            pending = db.execute("""SELECT 1 FROM private_requests
                WHERE binding=? AND ticket=? AND pending IS NOT NULL""", (binding, order)).fetchone()
            if pending:
                raise Invalid("已有待确认的派发，请先处理；未重复创建。")
            version, worker, _, raw, cwd = row
            history = json.loads(raw)
            request = uid("retry")
            draft = dict(id=order, version=version+1, worker=worker, request=request,
                         operation="replace", retry=True, model=history[0].get("model",""),
                         task=atomic_task(history[-1]["task"], cwd))
            if worker == "codex":
                draft["selection"] = (history[0].get("codex") or {}).get("selection",{})
            if worker=="antigravity" and history[0].get("agSession"):
                draft["agSession"] = history[0]["agSession"]
                draft["agSessionTitle"] = history[0].get("agSessionTitle","")
                draft["agSessionLocked"] = True
            if history[0].get("file"):
                draft["retryFile"] = history[0]["file"]
                draft["retryAccess"] = history[0].get("access","inspect")
            db.execute("INSERT INTO private_requests VALUES(?,?,?,?)",
                       (request, binding, order, json.dumps(draft)))
        return {"status":"pending", "request":request}

    def _session(self, db, session):
        host = db.execute("SELECT body,seen FROM native_hosts WHERE agent='deepseek'").fetchone()
        if host and time.time() - host[1] < 15 and json.loads(host[0]).get('private_orders'):
            for item in json.loads(host[0])['sessions']:
                if item['id'] == session and item.get('workspace'):
                    return item
        raise Invalid('请先在 DSH 打开主管对话并连接 SR。')

    def _ag_sessions(self, args):
        sql = """SELECT pending FROM private_requests
                 WHERE binding=? AND request=? AND pending IS NOT NULL"""
        key = (args['binding'],args['request'])
        with self.store.connect() as db:
            row = db.execute(sql,key).fetchone()
        if not row:
            raise Invalid("工单已变化，请刷新。")
        draft = json.loads(row[0])
        if draft["worker"]!="antigravity" or draft.get("returnState"):
            raise Invalid("只有待确认的 Antigravity 工单可以选会话。")
        rows = desktop_queue.existing_conversations()
        if args["operation"]=="ag-sessions":
            return {"sessions":rows}
        selected = next((x for x in rows if x["id"]==args.get("conversation") and x["idle"]),None)
        if not selected or draft.get("agSessionLocked"):
            raise Invalid("无法选择该会话，可能已锁定、失效或正忙。")
        with self.lock, self.store.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            latest = db.execute(sql,key).fetchone()
            if latest != row:
                raise Invalid("工单已变化，请刷新。")
            draft.update(agSession=selected["id"],agSessionTitle=selected["title"])
            self._replace_draft(db,args["binding"],draft)
        return {"saved":True}

    def _decide(self, args):
        # Native discovery can block. Never hold a database writer while waiting.
        if args['operation'] == 'approve':
            with self.store.connect() as db:
                row = db.execute('SELECT pending FROM private_requests WHERE binding=? AND request=?',
                                 (args['binding'], args['request'])).fetchone()
                if not row or not row[0]:
                    raise Invalid('确认已失效，请刷新工单。')
                preview = json.loads(row[0])
                if preview.get('returnState'):
                    raise Invalid('已退回 DSH，等待新的子任务。')
                selection = preview.get('selection', self._default(db, args['binding']))
            if preview['worker'] == 'antigravity':
                self._check_ag(preview['model'])
                if preview['model'].startswith(desktop_queue.EXACT_PREFIX) and desktop_queue.foreground_enabled():
                    session_id = preview.get('agSession')
                    if not session_id or args.get('conversation') != session_id:
                        raise Invalid('请选择并核对本单接收会话；没有新建。')
                    if not any(x['id']==session_id and x['idle'] for x in desktop_queue.existing_conversations()):
                        raise Invalid('原会话不存在或正忙；没有派发，也没有新建。')
            elif preview['operation'] == 'replace':
                models = self._catalog()
                if selection:
                    validate_codex_model(models, selection)
        with self.lock:
            with self.store.connect() as db:
                db.execute('BEGIN IMMEDIATE')
                row = db.execute("""SELECT r.pending,d.session,d.cwd FROM private_requests r
                    JOIN private_desks d ON d.binding=r.binding WHERE r.binding=? AND r.request=?""",
                    (args['binding'], args['request'])).fetchone()
                if not row or not row[0]:
                    raise Invalid('确认已失效，请刷新工单。')
                draft = json.loads(row[0])
                order, version = draft['id'], draft['version']
                db.execute('UPDATE private_requests SET pending=NULL WHERE request=?', (args['request'],))
                if args['operation'] == 'reject':
                    if not db.execute("SELECT 1 FROM private_orders WHERE binding=? AND id=? AND status!='closed'",
                                      (args['binding'], order)).fetchone():
                        db.execute('DELETE FROM private_order_meta WHERE binding=? AND ticket=?',
                                   (args['binding'], order))
                    return {'saved': True}
                if draft != preview or args.get('worker', draft['worker']) != draft['worker']:
                    raise Invalid('工单已变化，请刷新后重新确认。')
                if draft['worker'] == 'antigravity' and args.get('model', draft['model']) != draft['model']:
                    raise Invalid('Antigravity 模型已变化，请刷新后重新确认。')
                if self.stop.is_set() or self._session(db, row[1])['workspace'] != row[2]:
                    raise Invalid('请先恢复 DSH 原对话。')
                safe_task = atomic_task(draft['task'],row[2])
                history = [dict(task=safe_task, model=draft['model'], sentAt=int(time.time()))]
                if draft['worker']=='antigravity':
                    for key in ('agSession','agSessionTitle'):
                        if key in draft:
                            history[0][key] = draft[key]
                grant = None
                if draft.get("retryFile"):
                    if ('file' not in args or args.get('workspace') != row[2] or
                        relative_name(row[2], args['file']) != draft['retryFile'] or
                        args.get('access','inspect') != draft['retryAccess']):
                        raise Invalid("重新发送前，请重新确认之前的同一份文件和授权方式。")
                if 'file' in args:
                    if args.get('workspace') != row[2]:
                        raise Invalid('工作区已变化，请重新确认。')
                    if draft['worker']=='antigravity' and not draft['model'].startswith(desktop_queue.EXACT_PREFIX):
                        raise Invalid('文件交付需要已验证的桌面模型。')
                    grant = NativeGrant(row[2],args['file'],args.get('access','inspect'))
                    history[0]['access'] = grant.mode
                    history[0]['file'] = grant.name
                if draft['worker'] == 'codex':
                    if selection != draft.get('selection', self._default(db, args['binding'])) or args.get('selection', selection) != selection:
                        raise Invalid('模型或思考强度已更新，请刷新后重新确认。')
                    history[0]['codex'] = dict(selection=selection)
                if draft['operation'] == 'replace':
                    if draft.get("retry") and not db.execute(
                        "SELECT 1 FROM private_orders WHERE id=? AND binding=? AND version=? AND status='uncertain'",
                        (order,args["binding"],version-1)).fetchone():
                        raise Invalid("原工单状态已变化，请核对原生回执。")
                    saved = db.execute("""INSERT INTO private_handoffs
                        SELECT id,version,worker,history FROM private_orders
                        WHERE id=? AND binding=? AND version=? AND status NOT IN ('closed','reviewed')""",
                        (order, args['binding'], version-1))
                    if saved.rowcount != 1:
                        raise Invalid('工单已变化，请重新确认交接。')
                db.execute('INSERT OR REPLACE INTO private_orders VALUES(?,?,?,?,?,?,?,0)',
                           (order, args['binding'], version, draft['worker'], 'running',
                            json.dumps(history), args['request']))
            return self._start(order, version, draft['worker'], draft['model'], history, grant)

    @staticmethod
    def _replace_draft(db,binding,draft,**updates):
        db.execute('UPDATE private_requests SET pending=NULL WHERE request=?',(draft['request'],))
        draft.update(updates,request=uid('edit'))
        db.execute('INSERT INTO private_requests VALUES(?,?,?,?)',
                   (draft['request'],binding,draft['id'],json.dumps(draft)))

    def control(self, args):
        if args['operation'] in ('revise','return-to-dsh','cancel-return'):
            with self.lock, self.store.connect() as db:
                db.execute('BEGIN IMMEDIATE')
                row=db.execute("""SELECT r.pending,d.cwd FROM private_requests r JOIN private_desks d
                    ON r.binding=d.binding WHERE r.binding=? AND r.request=? AND r.pending IS NOT NULL""",
                    (args['binding'],args['request'])).fetchone()
                if not row:
                    raise Invalid('工单已更新，请刷新。')
                draft=json.loads(row[0])
                if args['operation']=='return-to-dsh':
                    if draft.get('returnState'):
                        raise Invalid('这张工单已退回，未重复通知。')
                    draft['returnState']='queued'
                    draft['blocked']=False
                    try:
                        atomic_task(draft['task'],row[1])
                    except Invalid:
                        draft['blocked']=True
                else:
                    if args['operation']=='revise':
                        draft['task']=atomic_task(args['task'],row[1])
                    elif not draft.get('returnState'):
                        raise Invalid('退回状态已变化。')
                    draft.pop('returnState',None)
                    draft.pop('blocked',None)
                self._replace_draft(db,args['binding'],draft)
            return {'saved':True}
        if args['operation'] == 'codex-catalog':
            return {'models': self._catalog()}
        if args['operation'] in ('ag-sessions','ag-session-select'):
            return self._ag_sessions(args)
        if args['operation'] == 'ag-catalog':
            return {'models': self._ag_catalog(cli_only=True) if args.get('transport') == 'agy'
                    else self._ag_catalog()}
        if args['operation'] == 'handoff':
            return self._handoff(args)
        if args['operation'] == 'mark-reviewed':
            with self.lock, self.store.connect() as db:
                db.execute("BEGIN IMMEDIATE")
                return mark_reviewed(db,args['binding'],args['id'],args['version'])
        if args['operation'] == 'retry':
            return self._retry(args)
        if args['operation'] in ('codex-settings', 'ag-settings'):
            return self._configure(args)
        if args['operation'] == 'set-meta':
            binding = args.get('binding')
            ticket = args.get('id')
            with self.lock, self.store.connect() as db:
                db.execute('BEGIN IMMEDIATE')
                exists = (
                    db.execute("SELECT 1 FROM private_orders WHERE binding=? AND id=? AND status!='closed'", (binding, ticket)).fetchone()
                    or db.execute("SELECT 1 FROM private_requests WHERE binding=? AND ticket=? AND pending IS NOT NULL", (binding, ticket)).fetchone()
                )
                if not exists:
                    raise Invalid('工单不存在或已结束，请刷新。')
                self._save_meta(db, binding, ticket,
                                group_name=args.get('group') if 'group' in args else None,
                                step_label=args.get('step') if 'step' in args else None)
            return {'saved': True}
        if args['operation'] == 'detail':
            with self.store.connect() as db:
                row = db.execute("""SELECT worker,history,version FROM private_orders
                    WHERE binding=? AND id=? AND status!='closed'""", (args['binding'], args['id'])).fetchone()
                if not row:
                    raise Invalid('此工单已结束。')
                prior = [dict(version=v, worker=w, history=json.loads(h)) for v,w,h in db.execute(
                    'SELECT version,worker,history FROM private_handoffs WHERE ticket=? ORDER BY version', (args['id'],))]
                return dict(worker=row[0], history=json.loads(row[1]), version=row[2], prior=prior)
        if args['operation'] in ('approve', 'reject'):
            return self._decide(args)
        with self.lock, self.store.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            session = args['session']
            if args['operation'] == 'bind':
                item = self._session(db, session)
                if Path(tempfile.gettempdir()).resolve().is_relative_to(Path(item['workspace']).resolve()):
                    raise Invalid('系统临时目录位于项目内，请选择更具体的工程目录。')
                for table in ('native_bindings', 'parallel_tasks', 'private_desks'):
                    if db.execute(f'SELECT 1 FROM {table} WHERE session=?', (session,)).fetchone():
                        raise Invalid('这条对话已有绑定，请选一条独立 DSH 对话。')
                db.execute('INSERT INTO private_desks VALUES(?,?,?,?)',
                           (session, item.get('title') or 'DSH 私密会话', item['workspace'], uid('desk')))
            elif args['operation'] in ('unbind', 'close'):
                binding = args['binding']
                if not db.execute('SELECT 1 FROM private_desks WHERE session=? AND binding=?',
                                  (session, binding)).fetchone():
                    raise Invalid('绑定已变更。')
                if args['operation'] == 'unbind':
                    db.execute('DELETE FROM private_codex_defaults WHERE binding=?', (binding,))
                    db.execute('DELETE FROM private_ag_defaults WHERE binding=?', (binding,))
                    db.execute('DELETE FROM private_desks WHERE binding=?', (binding,))
                    db.execute('DELETE FROM private_requests WHERE binding=?', (binding,))
                    db.execute('DELETE FROM private_order_meta WHERE binding=?', (binding,))
                    ids = db.execute('SELECT id FROM private_orders WHERE binding=?', (binding,)).fetchall()
                else:
                    ids = db.execute('SELECT id FROM private_orders WHERE binding=? AND id=? AND version=?',
                                     (binding, args['id'], args['version'])).fetchall()
                    if not ids:
                        raise Invalid('工单已更新，请刷新后重试。')
                for (order,) in ids:
                    db.execute('UPDATE private_requests SET pending=NULL WHERE ticket=?', (order,))
                    db.execute('DELETE FROM private_handoffs WHERE ticket=?', (order,))
                    db.execute('DELETE FROM private_order_meta WHERE ticket=?', (order,))
                    self._cancel(order)
                    db.execute("UPDATE private_orders SET status='closed', history='[]' WHERE id=?", (order,))
                if args['operation'] == 'unbind':
                    db.execute('DELETE FROM private_orders WHERE binding=?', (binding,))
            else:
                raise Invalid('未知工单操作。')
        return {'saved': True}

    def _cancel(self, order):
        event = self.active.pop(order, None)
        if event:
            event.set()

    def command(self, actor, args):
        if actor != 'deepseek':
            raise PermissionError('只有 DSH 主管可使用私密工单。')
        if args['operation'] == 'models':
            self.command(actor, {**args, 'operation': 'list'})
            return self._ag_catalog()
        with self.lock:
            with self.store.connect() as db:
                db.execute('BEGIN IMMEDIATE')
                session = args['session']
                row = db.execute('SELECT cwd,binding FROM private_desks WHERE session=?',
                                 (session,)).fetchone()
                if self.stop.is_set() or not row or row[1] != args.get('binding'):
                    raise Invalid('请在 SR 中绑定当前 DSH 对话。')
                cwd, binding = row
                if self._session(db, session)['workspace'] != cwd:
                    raise Invalid('DSH 工作区已变化，请重新绑定。')
                operation = args['operation']
                if operation == 'list':
                    desk = self.snapshot(binding)[0]
                    return [{k:v for k,v in o.items() if k not in {'codex', 'rounds'}} for o in desk['orders']] + [dict(id=d['id'], version=d['version'], status='pending', **({'group': d['group']} if d.get('group') else {}), **({'step': d['step']} if d.get('step') else {}))
                                             for d in desk['pending']]
                order = args.get('id')
                previous = db.execute("""SELECT version,worker,status,history FROM private_orders
                                      WHERE binding=? AND id=?""", (binding, order)).fetchone()
                pending = db.execute("SELECT pending FROM private_requests WHERE ticket=? AND binding=? AND pending IS NOT NULL",
                                     (order, binding)).fetchone()
                if operation in ('claim-return','sent-return','split'):
                    draft=json.loads(pending[0]) if pending else {}
                    phase=draft.get('returnState')
                    if not phase or draft.get('request')!=args.get('returnId'):
                        if operation=='split':
                            raise Invalid('退回已失效，请勿另建或重复提交。')
                        return {'ready':False}
                    if operation=='split':
                        if phase not in ('claimed','sent'):
                            raise Invalid('退回通知尚未领取。')
                        task=atomic_task(args.get('task'),cwd)
                        if task==draft['task']:
                            raise Invalid('请改为一个更小的匿名步骤，勿重复原工单。')
                        draft.pop('returnState')
                        draft.pop('blocked',None)
                        self._save_meta(db, binding, order,
                                        group_name=args.get('group') if 'group' in args else None,
                                        step_label=args.get('step') if 'step' in args else None)
                        self._replace_draft(db,binding,draft,task=task,resubmitted=True)
                        return dict(id=order,version=draft['version'],status='pending')
                    if phase!=('queued' if operation=='claim-return' else 'claimed'):
                        return {'ready':False}
                    draft['returnState']='claimed' if operation=='claim-return' else 'sent'
                    db.execute('UPDATE private_requests SET pending=? WHERE request=?',
                               (json.dumps(draft),draft['request']))
                    return dict(ready=True,blocked=draft.get('blocked',False))
                if operation == 'claim':
                    if pending:
                        return {'ready': False}
                    claimed = db.execute("""UPDATE private_orders SET notified=1 WHERE id=? AND binding=?
                        AND version=? AND notified=0 AND status IN ('answered','uncertain')""",
                        (order, binding, args['version']))
                    return {'ready': claimed.rowcount == 1}
                if operation == 'status':
                    if pending:
                        return dict(id=order, version=json.loads(pending[0])['version'], status='pending')
                    if not previous:
                        raise Invalid('未找到本会话工单。')
                    version, worker, status, history = previous
                    last = json.loads(history)[-1] if status != 'closed' else {}
                    return dict(id=order, version=version, worker=worker, status=status,
                                result='已人工确认完成；未收到自动回执。' if status=='reviewed' else last.get('result', ''))
                if pending:
                    raise Invalid('此单正在等待 SR 确认。')
                task = args.get('task')
                task = self._validate_task(task, cwd)
                worker = args.get('worker')
                if worker not in ('codex', 'antigravity'):
                    raise Invalid('执行者无效。')
                model = args.get('model') or ''
                if worker == 'codex':
                    model = ''
                if not isinstance(model, str) or len(model) > 150:
                    raise Invalid('模型标识无效。')
                if worker == 'antigravity' and operation != 'reply':
                    model = self._ag_default(db, binding) or model
                request = args['request']
                if not isinstance(request, str) or not request or db.execute(
                        'SELECT 1 FROM private_requests WHERE request=?', (request,)).fetchone():
                    raise Invalid('请查询原工单，避免重复派发。')
                if operation == 'new' and not order:
                    order, version, history = uid('order'), 1, []
                elif previous and previous[0] == args.get('version') and previous[2] not in ('closed','reviewed'):
                    version = previous[0] + 1
                    if operation == 'reply' and previous[1] == worker and previous[2] == 'answered':
                        history = json.loads(previous[3])
                        atomic_task(history[0]['task'],cwd)
                        if worker == 'antigravity':
                            model = history[-1]['model']
                            if model.startswith(desktop_queue.EXACT_PREFIX) and desktop_queue.foreground_enabled() and not history[0].get('agSession'):
                                raise Invalid('旧工单没有已确认的会话，请发起重新授权并选择已有会话。')
                        if len(history) >= 8 or history[-1]['model'] != model:
                            raise Invalid('返修已达上限或模型有变，请重新授权。')
                    elif operation == 'replace':
                        history = []
                    else:
                        raise Invalid('请等待回复，换人或失败后重试需重新授权。')
                else:
                    raise Invalid('工单状态已变化，请查询最新版本。')
                self._save_meta(db, binding, order,
                                group_name=args.get('group') if 'group' in args else None,
                                step_label=args.get('step') if 'step' in args else None)
                draft = None
                if operation != 'reply':
                    draft = json.dumps(dict(request=request, id=order, version=version, worker=worker,
                                            model=model, task=task, operation=operation))
                db.execute('INSERT INTO private_requests VALUES(?,?,?,?)', (request, binding, order, draft))
                if draft:
                    return dict(id=order, version=version, status='pending')
                history.append(dict(task=task, model=model, sentAt=int(time.time())))
                prompt = self._prompt(history[-1:] if history[0].get('codex', {}).get('thread') else history)
                if len(prompt) > 96000:
                    raise Invalid('工单过长，请整理材料后重新授权。')
                db.execute('INSERT OR REPLACE INTO private_orders VALUES(?,?,?,?,?,?,?,0)',
                           (order, binding, version, worker, 'running', json.dumps(history), request))
            return self._start(order, version, worker, model, history)

    @staticmethod
    def _prompt(history):
        # Native thread metadata stays in the panel, outside the worker's prompt.
        messages = [dict(task=worker_text(history[-1]['task']))]
        return INSTRUCTION + '\n' + json.dumps(messages, ensure_ascii=False)

    def _start(self, order, version, worker, model, history, grant=None):
        self._cancel(order)
        info = history[0].get('codex', {})
        prompt = self._prompt(history[-1:] if info.get('thread') else history)
        if grant:
            prompt = worker_text(history[0]['task'])
        cancel = self.active[order] = threading.Event()
        threading.Thread(target=self._run, args=(order, version, worker, model, prompt, cancel, info, grant, history[0].get("agSession")),
                         daemon=True, name='SR-private-order').start()
        return dict(id=order, version=version, status='running')

    def _run(self, order, version, worker, model, prompt, cancel, info, grant=None, conversation=None):
        artifacts = []
        if cancel.is_set() or self.stop.is_set():
            return
        reserved = False
        try:
            if worker=="antigravity" and model.startswith(desktop_queue.EXACT_PREFIX):
                if not conversation and desktop_queue.foreground_enabled():
                    raise Invalid("请先选择已有 Antigravity 会话；没有新建。")
                if conversation:
                    with self.lock:
                        if conversation in self._ag_busy:
                            raise Invalid("同一会话正在执行另一张工单；未派发。")
                        self._ag_busy.add(conversation)
                        reserved = True
            if cancel.is_set() or self.stop.is_set():
                raise Invalid("工单已停止，未派发。")
            if grant:
                with tempfile.TemporaryDirectory(prefix='sr-order-',ignore_cleanup_errors=True) as folder:
                    prompt=grant.stage(folder,prompt)
                    if cancel.is_set() or self.stop.is_set():
                        raise Invalid("工单已停止，未派发。")
                    if worker=='codex':
                        answer=self._codex(info,prompt,cancel,order,version,grant=grant)
                    else:
                        answer=desktop_queue.run(prompt,cancel,self.stop,
                            model=model.removeprefix(desktop_queue.EXACT_PREFIX),files=grant.scope(),conversation=conversation)
                    if not cancel.is_set() and not self.stop.is_set():
                        answer=grant.collect(answer)
            elif worker == 'codex':
                answer = self._codex(info, prompt, cancel, order, version)
            else:
                with tempfile.TemporaryDirectory(prefix='sr-order-', ignore_cleanup_errors=True) as folder:
                    answer = self._antigravity(folder, prompt, model, cancel, conversation=conversation) if conversation else self._antigravity(folder, prompt, model, cancel)
            if isinstance(answer, agy.Delivery):
                artifacts = list(answer.artifacts)
                answer = answer.for_supervisor()
            if not answer or len(answer) > 64000:
                raise Invalid('未取得有效文本交付或超过 64000 字，请检查原生执行。')
            status = 'answered'
        except Exception as exc:
            status, answer = 'uncertain', str(exc)[:500] or '原生执行中断，请核实后重新授权。'
        with self.lock, self.store.connect() as db:
            if reserved:
                self._ag_busy.discard(conversation)
            if self.active.get(order) is not cancel:
                return
            self.active.pop(order)
            if grant and status == 'answered':
                db.execute('BEGIN IMMEDIATE')
                if self.stop.is_set() or cancel.is_set() or not db.execute(
                        "SELECT 1 FROM private_orders WHERE id=? AND version=? AND status='running'",
                        (order, version)).fetchone():
                    status, answer = 'uncertain', '授权已结束，未写入。'
                else:
                    try:
                        answer = grant.deliver(answer,self.store.path.parent)
                    except (Invalid, OSError) as exc:
                        status, answer = 'uncertain', str(exc) if isinstance(exc, Invalid) else '文件写回失败，请核对磁盘。'
            if worker == 'codex':
                db.execute("""UPDATE private_orders SET history=json_set(history,'$[0].codex',json(?))
                              WHERE id=? AND version=? AND status='running'""", (json.dumps(info), order, version))
            db.execute("""UPDATE private_orders SET status=?,history=json_set(history,'$[#-1].result',?,
                        '$[#-1].artifacts',json(?),'$[#-1].answeredAt',?)
                        WHERE id=? AND version=? AND status='running'""",
                       (status, answer, json.dumps(artifacts, ensure_ascii=False), int(time.time()), order, version))
        self._notify()

    def _codex(self, info, prompt, cancel, order, version, *, grant=None):
        rpc = NativeRPC(data_dir=self.store.path.parent)
        try:
            selection = info.get('selection', {})
            if selection:
                validate_codex_model(codex_models(rpc), selection)
            root = Path(os.environ.get('LOCALAPPDATA') or Path.home()) / 'StageRelay' / 'PrivateOrders'
            folder = grant.folder if grant else root / order
            folder.mkdir(parents=True, exist_ok=True)
            writable = grant and grant.mode=='export'
            params = dict(cwd=str(folder), sandbox='workspace-write' if writable else 'read-only',
                          approvalPolicy='untrusted' if grant else 'never')
            if selection:
                params['model'] = selection['model']
            if info.get('thread'):
                result = rpc.request('thread/resume', dict(params, threadId=info['thread'], excludeTurns=True))
                if result['thread']['id'] != info['thread']:
                    raise Invalid('原生会话不匹配，已停止发送。')
            else:
                result = rpc.request('thread/start', dict(params, ephemeral=False, serviceName='stage-relay'))
                info['thread'] = result['thread']['id']
            session = info['thread']
            info['model'] = result.get('model')
            info['effort'] = selection.get('reasoningEffort') or result.get('reasoningEffort')
            if not info.get('title'):
                title = time.strftime('SR 工单 · %m月%d日 %H:%M') + ' · ' + order[-5:]
                rpc.request('thread/name/set', dict(threadId=session, name=title))
                info['title'] = title
            with self.store.connect() as db:
                saved = db.execute("""UPDATE private_orders SET history=json_set(history,'$[0].codex',json(?))
                                    WHERE id=? AND version=? AND status='running'""", (json.dumps(info), order, version))
                if not saved.rowcount:
                    return
            if cancel.is_set() or self.stop.is_set():
                return
            options = dict(threadId=session, input=[dict(type='text', text=prompt, text_elements=[])])
            if grant and grant.ext in {'.png','.jpg','.jpeg','.webp'}:
                options['input'].append(dict(type='localImage',path=str(grant.source)))
            if selection:
                options['model'] = selection['model']
            if selection.get('reasoningEffort'):
                options['effort'] = selection['reasoningEffort']
            turn = rpc.request('turn/start', options)['turn']['id']
            deadline = time.monotonic() + 900
            answer = ''
            while time.monotonic() < deadline and not cancel.is_set() and not self.stop.is_set():
                try:
                    event = rpc.incoming.get(timeout=0.5)
                except queue.Empty:
                    continue
                method, data = event['method'], event.get('params', {})
                if 'id' in event:
                    rpc.send(dict(id=event['id'], error=dict(code=-32601, message='No extra permissions')))
                elif method == 'stage-relay/disconnected':
                    raise Invalid('Codex 原生会话断开。')
                elif data.get('threadId') == session:
                    if method == 'item/completed' and data['item']['type'] == 'agentMessage':
                        answer = data['item'].get('text', '')
                    if method == 'turn/completed' and data['turn']['id'] == turn:
                        if data['turn'].get('status') != 'completed':
                            raise Invalid(str(data['turn'].get('error') or 'Codex 执行中断'))
                        return answer
            rpc.request('turn/interrupt', dict(threadId=session, turnId=turn), timeout=5)
            raise Invalid('Codex 超时或已停止。')
        finally:
            rpc.close()

    def _antigravity(self, folder, prompt, model, cancel, conversation=None):
        if model.startswith(desktop_queue.EXACT_PREFIX):
            return desktop_queue.run(prompt, cancel, self.stop, model=model.removeprefix(desktop_queue.EXACT_PREFIX), conversation=conversation)
        if model == desktop_queue.MODEL:
            raise Invalid('请指定 Antigravity 桌面模型，不会使用项目默认模型。')
        if model.startswith(agy.PREFIX):
            raise Invalid('agy 备用入口已关闭。')
        if desktop_queue.enabled() or (self.store.path.parent / 'desktop-pairing.json').exists():
            raise Invalid('该配对不允许使用旧桌面入口。')
        loop = self.panel.antigravity_loop
        if not loop:
            raise Invalid('请先打开 Antigravity。')
        app = loop.connect()
        if not any(m['model'] == model for m in app.models()):
            raise Invalid('该模型不可用。')
        refusal = loop.model_refusal(None, selected=model)
        if refusal:
            raise Invalid(refusal)
        session = app.start(folder, model)
        if cancel.is_set() or self.stop.is_set():
            return
        app.send(session, prompt, model)
        deadline = time.monotonic() + 900
        while time.monotonic() < deadline and not cancel.wait(2) and not self.stop.is_set():
            steps = app.steps(session)
            if not steps or not antigravity.finished(steps):
                continue
            tail = steps[-1]
            if tail['type'] == antigravity.ERROR_STEP:
                raise Invalid('Antigravity 执行出错，请检查原生会话。')
            if tail['type'] == antigravity.ASSISTANT_STEP:
                response = tail.get('plannerResponse') or {}
                return response.get('modifiedResponse') or response.get('response')
        app.cancel(session)
        raise Invalid('Antigravity 超时或已请求停止。')
