import queue
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from relay.domain import Invalid, Store
from relay.codex import NativeError
from relay.private_orders import PrivateDesk
from relay.runtime import Runtime


class PrivateOrders(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        store = Store(Path(temp.name) / 'test.sqlite3')
        self.runtime = Runtime(store)
        self.desk = PrivateDesk(SimpleNamespace(store=store))
        self.desk._ag_catalog = Mock(return_value=[dict(model='m'), dict(model='other')])
        self.desk._catalog = Mock(return_value=[dict(model='sample')])
        self.desk._codex = Mock(return_value='first patch')
        self.desk._antigravity = Mock(return_value='second patch')
        self.host = dict(app='dsh', private_orders=True, sessions=[
            dict(id='main', title='private name', workspace=temp.name, status='idle')])
        self.poll()
        self.desk.control(dict(operation='bind', session='main'))
        self.binding = self.poll()['private_desks']['main']
        self.base = dict(binding=self.binding, session='main')
        self.new = dict(operation='new', worker='codex', task='parse a number', request='one')

    def poll(self):
        return self.runtime.poll('deepseek', self.host)

    def send(self, **args):
        return self.desk.command('deepseek', self.base | args)

    def wait_answer(self, order):
        for _ in range(150):
            result = self.send(operation='status', id=order)
            if result['status'] != 'running':
                self.assertEqual(result['status'], 'answered', result)
                return result
            time.sleep(.02)
        self.fail('timeout')

    def test_retry_is_explicit_fresh_version_and_keeps_failed_receipt(self):
        order = self.send(**self.new)["id"]
        self.desk.control(dict(operation="approve", binding=self.binding, request="one"))
        self.wait_answer(order)
        with self.desk.store.connect() as db:
            db.execute("UPDATE private_orders SET status='uncertain' WHERE id=?", (order,))
        request = dict(operation="retry", binding=self.binding, id=order, version=1)
        draft = self.desk.control(request)
        self.assertEqual(self.desk._codex.call_count, 1)
        with self.assertRaises(Invalid):
            self.desk.control(request)
        approval = dict(operation="approve", binding=self.binding, request=draft["request"])
        self.desk.control(approval)
        self.wait_answer(order)
        self.assertEqual(self.desk._codex.call_count, 2)
        detail = self.desk.control(dict(operation="detail",binding=self.binding,id=order))
        self.assertEqual(detail["version"], 2)
        self.assertEqual(detail["prior"][0]["history"][-1]["result"],"first patch")
        with self.assertRaises(Invalid):
            self.desk.control(approval)

    def test_manual_review_keeps_original_receipt_and_does_not_start_worker(self):
        order = self.send(**self.new)["id"]
        self.desk.control(dict(operation="approve", binding=self.binding, request="one"))
        self.wait_answer(order)
        call = dict(operation="mark-reviewed", binding=self.binding,id=order,version=1)
        with self.assertRaises(Invalid):
            self.desk.control(call)
        with self.desk.store.connect() as db:
            db.execute("UPDATE private_orders SET status='uncertain' WHERE id=?", (order,))
        with self.assertRaises(Invalid):
            self.desk.control(call | {"version":2})
        self.assertEqual(self.desk.control(call)["status"],"reviewed")
        self.assertEqual(self.send(operation="status",id=order)["status"],"reviewed")
        detail = self.desk.control(dict(operation="detail",binding=self.binding,id=order))
        self.assertEqual(detail["history"][-1]["result"],"first patch")
        self.assertTrue(detail["history"][-1]["manualReviewedAt"])
        with self.assertRaises(Invalid):
            self.desk.control(call | {"operation":"retry"})
        self.assertEqual(self.desk._codex.call_count,1)

    def test_retry_requires_fresh_authorization_for_same_file_and_access(self):
        order = self.send(**self.new)["id"]
        self.desk.control(dict(operation="approve",binding=self.binding,request="one"))
        self.wait_answer(order)
        workspace = self.host["sessions"][0]["workspace"]
        Path(workspace,"synthetic.txt").write_text("synthetic",encoding="utf-8")
        with self.desk.store.connect() as db:
            db.execute("""UPDATE private_orders SET status='uncertain',
                history=json_set(history,'$[0].file','synthetic.txt','$[0].access','inspect') WHERE id=?""",(order,))
        pending = self.desk.control(dict(operation="retry", binding=self.binding,id=order,version=1))
        approval = dict(operation="approve",binding=self.binding,request=pending["request"])
        with self.assertRaises(Invalid):
            self.desk.control(approval)
        with self.assertRaises(Invalid):
            self.desk.control(approval|dict(workspace=workspace,file="synthetic.txt",access="export"))
        self.desk.control(approval|dict(workspace=workspace,file="synthetic.txt",access="inspect"))
        self.wait_answer(order)
        self.assertEqual(self.desk.control(dict(operation="detail",binding=self.binding,id=order))["history"][0]["access"],"inspect")

    def test_panel_only_and_scope(self):
        with self.assertRaises(PermissionError):
            self.desk.command('codex', self.base | self.new)
        with self.assertRaises(Invalid):
            self.send(**(self.new | dict(session='other')))
        with self.assertRaises(Invalid):
            self.send(**(self.new | dict(task=self.host['sessions'][0]['workspace'])))
        order = self.send(**self.new, confirmed=True)
        self.assertEqual(order['status'], 'pending')
        self.assertEqual(self.desk.snapshot()[0]['pending'][0]['task'], self.new['task'])
        self.desk.control(dict(operation='reject', binding=self.binding, request='one'))
        with self.assertRaises(Invalid):
            self.desk.control(dict(operation='approve', binding=self.binding, request='one'))
        self.desk._codex.assert_not_called()
        self.assertEqual(self.poll()['private_notices'], [])
        self.assertNotIn('private_desks', self.runtime.poll('codex', dict(app='codex', sessions=[])))

    def test_repair_and_explicit_replacement(self):
        order = self.send(**self.new)['id']
        approval = dict(operation='approve', binding=self.binding, request='one')
        self.desk.control(approval)
        self.assertEqual(self.wait_answer(order)['result'], 'first patch')
        with self.assertRaises(Invalid):
            self.desk.control(approval)
        notice, = self.poll()['private_notices']
        self.assertTrue(self.send(operation='claim', **notice)['ready'])
        self.assertFalse(self.send(operation='claim', **notice)['ready'])
        self.assertEqual(self.poll()['private_notices'], [])
        reply = dict(operation='reply', worker='codex', task='cover negatives', request='two', id=order, version=1)
        with self.assertRaises(Invalid):
            self.send(**(reply | dict(worker='antigravity', model='m')))
        self.send(**reply)
        self.wait_answer(order)
        prompt = self.desk._codex.call_args.args[1]
        self.assertNotIn('first patch', prompt)
        self.assertIn('cover negatives',prompt)
        self.assertNotIn('private name', prompt)
        self.assertNotIn(self.host['sessions'][0]['workspace'], prompt)
        with self.assertRaises(Invalid):
            self.send(**reply)
        self.send(operation='replace', worker='antigravity', model='m', task='new spec',
                  request='three', id=order, version=2)
        self.desk._antigravity.assert_not_called()
        self.desk.control(approval | dict(request='three'))
        self.assertEqual(self.wait_answer(order)['result'], 'second patch')
        self.assertNotIn('first patch', self.desk._antigravity.call_args.args[1])
        self.desk.control(self.base | dict(operation='close', id=order, version=3))
        with self.assertRaises(Invalid):
            self.send(**(reply | dict(version=3, request='four')))
        self.assertEqual(self.desk.snapshot()[0]['orders'], [])

    def test_model_override_is_pinned_to_resumable_native_thread(self):
        del self.desk._codex
        calls = []
        rpc = Mock(incoming=queue.Queue())

        def request(method, args):
            calls.append((method, args))
            if method == 'model/list':
                return {'data': [dict(model='sample', supportedReasoningEfforts=[
                    dict(reasoningEffort='low'), dict(reasoningEffort='high')])]}
            if method in ('thread/start', 'thread/resume'):
                return dict(thread=dict(id='native'), model='sample')
            if method == 'turn/start':
                rpc.incoming.put(dict(method='item/completed', params=dict(
                    threadId='native', item=dict(type='agentMessage', text='done'))))
                turn = dict(id='turn', status='completed')
                rpc.incoming.put(dict(method='turn/completed', params=dict(threadId='native', turn=turn)))
                return dict(turn=turn)
            self.assertEqual(method, 'thread/name/set')

        rpc.request.side_effect = request
        self.desk._catalog = Mock(return_value=[dict(model='sample', efforts=['low','high'])])
        configure = dict(operation='codex-settings', binding=self.binding)
        default = dict(model='sample', reasoningEffort='low')
        selected = dict(model='sample', reasoningEffort='high')
        self.desk.control(dict(configure, selection=default))
        order = self.send(**self.new)['id']
        with self.assertRaises(NativeError):
            self.desk.control(dict(configure, request='one', selection=dict(model='sample', reasoningEffort='bad')))
        self.desk.control(dict(configure, request='one', selection=selected))
        approve = dict(operation='approve', binding=self.binding, request='one')
        with self.assertRaises(Invalid):
            self.desk.control(dict(approve, selection=default))
        with patch('relay.private_orders.NativeRPC', return_value=rpc), patch.dict(
                'os.environ', LOCALAPPDATA=str(self.desk.store.path.parent)):
            self.desk.control(dict(approve, selection=selected))
            self.wait_answer(order)
            self.send(operation='reply', worker='codex', task='repair', request='two', id=order, version=1)
            self.wait_answer(order)
        self.assertEqual(self.desk.snapshot()[0]['codexDefault'], default)
        self.assertEqual(self.desk.snapshot()[0]['orders'][0]['codex']['thread'], 'native')
        self.assertFalse(dict(calls)['thread/start']['ephemeral'])
        self.assertEqual(dict(calls)['thread/resume']['threadId'], 'native')
        turns = [args for method,args in calls if method == 'turn/start']
        self.assertEqual([(t['model'],t['effort']) for t in turns], [('sample','high')]*2)
        self.assertNotIn('parse a number', turns[1]['input'][0]['text'])
        self.assertNotIn('sample', turns[1]['input'][0]['text'])

    def test_late_result_cannot_overwrite(self):
        started = threading.Event()
        done = threading.Event()

        def delayed(info, prompt, cancel, order, version):
            started.set()
            cancel.wait(3)
            done.set()
            return 'late'

        self.desk._codex.side_effect = delayed
        order = self.send(**self.new)['id']
        approval = dict(operation='approve', binding=self.binding, request='one')
        self.desk.control(approval)
        self.assertTrue(started.wait(2))
        self.desk.control(dict(operation='ag-settings', binding=self.binding, selection=dict(model='m')))
        handoff = dict(operation='handoff', binding=self.binding, worker='antigravity',
                       task='work', id=order, version=1)
        pending = self.desk.control(handoff)
        with self.assertRaises(Invalid):
            self.desk.control(handoff)
        self.assertEqual(self.desk.snapshot()[0]['pending'][0]['model'], 'm')
        self.desk._antigravity.assert_not_called()
        self.desk._ag_catalog.return_value = []
        with self.assertRaises(Invalid):
            self.desk.control(approval | dict(request=pending['request']))
        self.assertFalse(done.is_set())
        self.desk._ag_catalog.return_value = [dict(model='m')]
        self.desk.control(approval | dict(request=pending['request']))
        self.assertTrue(done.wait(2))
        self.assertEqual(self.wait_answer(order)['result'], 'second patch')
        self.desk.control(self.base | dict(operation='unbind'))
        self.assertEqual(self.poll()['private_desks'], {})
        with self.assertRaises(Invalid):
            self.send(**self.new)

    def test_pending_change_and_reverse_transfer_keep_approvals_separate(self):
        order = self.send(**self.new)['id']
        proposal = dict(operation='handoff', binding=self.binding, id=order, task='clean spec')
        new = self.desk.control(dict(proposal, worker='antigravity', request='one'))['request']
        approval = dict(operation='approve', binding=self.binding)
        with self.assertRaises(Invalid):
            self.desk.control(dict(approval, request='one'))
        self.desk.control(dict(operation='ag-settings', binding=self.binding, request=new,
                               selection=dict(model='other')))
        with self.assertRaises(Invalid):
            self.desk.control(dict(approval, request=new, model='m'))
        self.desk.control(dict(approval, request=new, model='other'))
        self.wait_answer(order)
        self.desk._codex.assert_not_called()
        self.send(operation='reply', worker='antigravity', task='fix', id=order, version=1, request='repair')
        self.wait_answer(order)
        self.assertEqual(self.desk._antigravity.call_args.args[2], 'other')
        transfer = self.desk.control(dict(proposal, worker='codex', version=2))['request']
        self.desk.control(dict(approval, request=transfer))
        self.assertEqual(self.wait_answer(order)['result'], 'first patch')
        self.assertNotIn('second patch', self.desk._codex.call_args.args[1])
        detail = self.desk.control(dict(operation='detail', binding=self.binding, id=order))
        self.assertEqual(detail['prior'][0]['history'][-1]['result'], 'second patch')
        self.assertEqual(detail['version'], 3)

    def test_reject_handoff_keeps_original_order(self):
        order = self.send(**self.new)['id']
        self.desk.control(dict(operation='approve', binding=self.binding, request='one'))
        self.wait_answer(order)
        proposal = self.desk.control(dict(operation='handoff', binding=self.binding, id=order,
                                          task='clean spec', worker='antigravity', version=1))
        self.desk.control(dict(operation='reject', binding=self.binding, request=proposal['request']))
        self.assertEqual(self.wait_answer(order)['worker'], 'codex')
        self.desk._antigravity.assert_not_called()

    def test_handoff_revokes_file_grant_before_old_result(self):
        root=self.host['sessions'][0]['workspace']
        target=Path(root)/'demo.txt'
        target.write_bytes(b'initial')
        started=threading.Event()
        finished=threading.Event()
        def late(info,prompt,cancel,order,version,**kwargs):
            started.set()
            cancel.wait(4)
            kwargs['grant'].output.write_bytes(b'late')
            finished.set()
            return '{"content":"late","summary":"old"}'
        self.desk._codex.side_effect=late
        order=self.send(**self.new)['id']
        approval=dict(operation='approve',binding=self.binding,request='one')
        with self.assertRaises(Invalid):
            self.desk.control(approval | dict(file='demo.txt',workspace='other'))
        self.desk.control(approval | dict(file='demo.txt',workspace=root,access='export'))
        self.assertTrue(started.wait(2))
        req=self.desk.control(dict(operation='handoff',binding=self.binding,id=order,
                                   worker='antigravity',version=1,task='new'))['request']
        self.desk.control(dict(operation='ag-settings', binding=self.binding,request=req,selection=dict(model='m')))
        self.desk.control(approval | dict(request=req))
        self.assertTrue(finished.wait(2))
        self.assertEqual(self.wait_answer(order)['result'],'second patch')
        self.assertEqual(target.read_bytes(),b'initial')
        self.assertFalse((Path(root)/'private-deliveries').exists())
        self.assertNotIn('initial',self.desk._antigravity.call_args.args[1])

    def test_revise_requires_fresh_approval(self):
        with self.assertRaises(Invalid):
            self.send(**(self.new | dict(task='项目背景：不要转述')))
        order=self.send(**self.new)['id']
        self.desk.control(dict(operation='revise',binding=self.binding,request='one',task='only OK'))
        with self.assertRaises(Invalid):
            self.desk.control(dict(operation='approve',binding=self.binding,request='one'))
        draft=self.desk.snapshot()[0]['pending'][0]
        self.desk.control(dict(operation='approve',binding=self.binding,request=draft['request']))
        self.wait_answer(order)
        self.assertNotIn('parse a number',self.desk._codex.call_args.args[1])
        with self.assertRaises(Invalid):
            self.send(operation='reply',worker='codex',id=order,version=1,task='完整需求：其他项目',request='re')

    def test_codex_media_is_attached_only_after_approval(self):
        del self.desk._codex
        root=self.desk.store.path.parent
        path=root/'internal-name.png'
        path.write_bytes(b'opaque image')
        rpc=Mock(incoming=queue.Queue())
        frames=[]
        def request(method,args):
            if method=='thread/start':
                return dict(thread=dict(id='private'),model='sample')
            if method=='turn/start':
                text,image=args['input']
                self.assertNotIn(path.name,text['text'])
                self.assertEqual(image['type'],'localImage')
                frame=Path(image['path'])
                self.assertTrue(frame.is_file())
                self.assertNotEqual(frame,path)
                frames.append(frame)
                rpc.incoming.put(dict(method='item/completed',params=dict(threadId='private',
                    item=dict(type='agentMessage',text='red'))))
                turn=dict(id='t',status='completed')
                rpc.incoming.put(dict(method='turn/completed',params=dict(threadId='private',turn=turn)))
                return dict(turn=turn)
        rpc.request.side_effect=request
        with patch('relay.private_orders.NativeRPC',return_value=rpc),patch.dict('os.environ',LOCALAPPDATA=str(root)):
            ticket=self.send(**(self.new | dict(task='描述 internal-name.png 主色')))['id']
            rpc.request.assert_not_called()
            self.desk.control(dict(operation='approve',binding=self.binding,request='one',
                                   workspace=str(root),file=path.name,access='inspect'))
            self.assertEqual(self.wait_answer(ticket)['result'],'red')
            self.assertFalse(frames[0].exists())
            self.assertTrue(path.exists())

    def test_manual_return_only_after_click(self):
        self.host['private_returns']=True
        order=self.send(**self.new)['id']
        with self.desk.store.connect() as db:
            db.execute("UPDATE private_requests SET pending=json_set(pending,'$.task',?) WHERE request='one'",('x'*1224,))
        self.assertTrue(self.desk.snapshot()[0]['pending'][0]['privacyBlocked'])
        self.assertFalse(self.poll()['private_returns'])
        args=dict(operation='return-to-dsh',binding=self.binding,request='one')
        self.desk.control(args)
        with self.assertRaises(Invalid):
            self.desk.control(args)
        notice,=self.poll()['private_returns']
        self.assertEqual(notice['id'],order)
        self.assertNotIn('task',notice)
        with self.assertRaises(Invalid):
            self.desk.control(dict(args,operation='approve',request=notice['returnId']))
        with self.assertRaises(Invalid):
            self.send(**(notice | dict(session='other',operation='claim-return')))
        self.assertTrue(self.send(**notice,operation='claim-return')['blocked'])
        self.assertFalse(self.send(**notice,operation='claim-return')['ready'])
        self.assertFalse(self.poll()['private_returns'])
        self.assertTrue(self.send(**notice,operation='sent-return')['ready'])
        with self.assertRaises(Invalid):
            self.send(**notice,operation='split',task='x'*350)
        self.assertEqual(self.send(**notice,operation='split',worker='antigravity',task='normalize lowercase')['status'],'pending')
        with self.assertRaises(Invalid):
            self.send(**notice,operation='split',task='duplicate')
        draft=self.desk.snapshot()[0]['pending'][0]
        self.assertEqual(draft['worker'],'codex')
        self.assertTrue(draft['resubmitted'])
        self.assertNotIn('returnState',draft)
        self.desk._codex.assert_not_called()
        self.desk._antigravity.assert_not_called()
        self.desk.control(dict(args,operation='approve',request=draft['request']))
        self.wait_answer(order)
        self.desk._codex.assert_called_once()

    def test_cancel_return_invalidates_late_split(self):
        self.send(**self.new)
        args=dict(operation='return-to-dsh',binding=self.binding,request='one')
        self.desk.control(args)
        self.assertNotIn('private_returns',self.poll())
        self.host['private_returns']=True
        notice,=self.poll()['private_returns']
        self.send(**notice,operation='claim-return')
        self.desk.control(dict(args,operation='cancel-return',request=notice['returnId']))
        with self.assertRaises(Invalid):
            self.send(**notice,operation='split',task='late replacement')
        draft=self.desk.snapshot()[0]['pending'][0]
        self.assertEqual(draft['task'],self.new['task'])
        self.assertNotIn('returnState',draft)
        self.desk._codex.assert_not_called()

    def test_group_and_step_metadata_never_leaks_to_codex_or_antigravity_prompts(self):
        notified = []
        self.desk.panel.notify_change = lambda: notified.append(True)
        secret_group = '秘密内部代号·登录重构'
        secret_step = '2/3'
        order = self.send(**(self.new | dict(group=secret_group, step=secret_step)))['id']
        snap1 = self.desk.snapshot()[0]
        self.assertEqual(snap1['pending'][0]['group'], secret_group)
        self.assertEqual(snap1['pending'][0]['step'], secret_step)
        self.assertTrue(snap1['pending'][0]['privacyCheck']['ok'])

        # 1) Approve & run Codex: prompt must NEVER contain group or step.
        self.desk.control(dict(operation='approve', binding=self.binding, request='one'))
        self.wait_answer(order)
        codex_prompt = self.desk._codex.call_args.args[1]
        self.assertNotIn(secret_group, codex_prompt)
        self.assertNotIn(secret_step, codex_prompt)
        self.assertTrue(notified, 'completion must trigger panel notify_change')

        # 2) Rework reply keeps group/step metadata and still never leaks it.
        self.send(operation='reply', worker='codex', task='add edge cases', request='two', id=order, version=1)
        self.wait_answer(order)
        codex_prompt2 = self.desk._codex.call_args.args[1]
        self.assertNotIn(secret_group, codex_prompt2)
        self.assertNotIn(secret_step, codex_prompt2)

        # 3) Handoff to Antigravity: AG prompt also must NEVER contain group or step.
        handoff_req = self.desk.control(dict(
            operation='handoff', binding=self.binding, id=order, version=2,
            worker='antigravity', task='format iso date',
        ))['request']
        self.desk.control(dict(operation='ag-settings', binding=self.binding, request=handoff_req, selection=dict(model='m')))
        self.desk.control(dict(operation='approve', binding=self.binding, request=handoff_req, model='m'))
        self.wait_answer(order)
        ag_prompt = self.desk._antigravity.call_args.args[1]
        self.assertNotIn(secret_group, ag_prompt)
        self.assertNotIn(secret_step, ag_prompt)

        # 4) Snapshot carries merged multi-round timeline with timestamps and group/step.
        snap_done = self.desk.snapshot()[0]
        item = snap_done['orders'][0]
        self.assertEqual(item['group'], secret_group)
        self.assertEqual(item['step'], secret_step)
        self.assertEqual(len(item['rounds']), 3)
        self.assertTrue(item['rounds'][0]['handoff'])
        self.assertEqual(item['rounds'][0]['worker'], 'codex')
        self.assertEqual(item['rounds'][2]['worker'], 'antigravity')
        self.assertFalse(item['rounds'][2]['handoff'])
        self.assertTrue(item['rounds'][2]['sentAt'])
        self.assertTrue(item['rounds'][2]['answeredAt'])

        # 5) Panel set-meta updates group/step and close cleans up metadata table.
        self.desk.control(dict(operation='set-meta', binding=self.binding, id=order, group='新分组', step='3/3'))
        self.assertEqual(self.desk.snapshot()[0]['orders'][0]['group'], '新分组')
        self.assertEqual(self.desk.snapshot()[0]['orders'][0]['step'], '3/3')
        self.desk.control(self.base | dict(operation='close', id=order, version=3))
        with self.desk.store.connect() as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM private_order_meta WHERE ticket=?', (order,)).fetchone()[0], 0)

    def test_inspect_task_reports_specific_privacy_rules_and_highlights(self):
        from relay.private_scope import inspect_task

        clean = inspect_task('将 ISO 日期字符串转为 YYYY-MM-DD 格式，无效时返回 null。', self.host['sessions'][0]['workspace'])
        self.assertTrue(clean['ok'])
        self.assertEqual(clean['issues'], [])
        self.assertEqual(clean['lines'], 1)

        bad_text = '项目背景：为了迁移 https://internal.example/repo 且 token=abc\n1. 第一步改接口\n2. 第二步\n3. 第三步\n4. 第四步'
        checked = inspect_task(bad_text, self.host['sessions'][0]['workspace'])
        self.assertFalse(checked['ok'])
        codes = {i['code'] for i in checked['issues']}
        self.assertTrue({'too_many_lines', 'context_leak', 'url_or_path', 'credential', 'multi_step_list'} <= codes, codes)
        self.assertIn('项目背景', checked['highlights'])
        self.assertIn('https://internal.example/repo', checked['highlights'])

        # Blocked draft in DB surfaces privacyCheck + privacyBlocked in snapshot.
        self.send(**self.new)
        with self.desk.store.connect() as db:
            db.execute("UPDATE private_requests SET pending=json_set(pending,'$.task',?) WHERE request='one'", (bad_text,))
        draft = self.desk.snapshot()[0]['pending'][0]
        self.assertTrue(draft['privacyBlocked'])
        self.assertFalse(draft['privacyCheck']['ok'])
        self.assertGreaterEqual(len(draft['privacyCheck']['issues']), 4)
