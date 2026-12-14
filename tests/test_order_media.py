import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

from relay.domain import Invalid
from relay.order_media import NativeGrant
from relay.private_scope import atomic_task, worker_text


class Privacy(unittest.TestCase):
    def test_scope(self):
        for t in ('项目背景：某客户内部项目','1. abc\n2. def','x'*321,'https://example.org/',
                  'a\nb\nc\nd\ne',r'D:\different\customer\demo.txt','用户原话：帮我写代码'):
            with self.assertRaises(Invalid):
                atomic_task(t,'C:/work')
        self.assertEqual(atomic_task('只回复 OK','C:/work'),'只回复 OK')
        self.assertNotIn('client',worker_text('读取 client/sub/file.png'))


class Media(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root=Path(t.name).resolve()

    def test_native_bytes_and_outputs(self):
        for ext in ['.txt','.png','.mp4']:
            original=self.root/('secret'+ext)
            original.write_bytes(b'original unchanged')
            for mode in ['inspect','export']:
                grant=NativeGrant(self.root,original.name,mode)
                with tempfile.TemporaryDirectory(prefix='sr-order-') as folder:
                    msg=grant.stage(folder,'test')
                    self.assertNotIn('secret',msg)
                    self.assertNotIn('original unchanged',msg)
                    self.assertEqual(grant.source.read_bytes(),original.read_bytes())
                    if mode=='export':
                        with self.assertRaises(Invalid):
                            grant.collect('done')
                        grant.output.write_bytes(b'worker result')
                    answer=grant.collect('ok')
                result=grant.deliver(answer,self.root)
                if mode=='export':
                    output=Path(result.splitlines()[-2])
                    self.assertEqual(output.read_bytes(),b'worker result')
                else:
                    self.assertEqual(result,'ok')
                self.assertEqual(original.read_bytes(),b'original unchanged')

    def test_background_transcript_accepts_serialized_path_only_for_approved_file(self):
        from relay import desktop_queue as queue
        file = Path.cwd() / "synthetic-input.png"
        unrelated = file.with_name("different.png")
        grant = {"input": str(file), "output": None}
        def trace(p):
            return [{"tool_calls": [{"name": "read_file", "args": {"Path": json.dumps(str(p))}}]}]
        self.assertTrue(queue._approved_transcript_tools(trace(file), grant))
        self.assertFalse(queue._approved_transcript_tools(trace(unrelated), grant))
        self.assertFalse(queue._approved_transcript_tools(trace(file), None))

    def test_desktop_media_one_ticket(self):
        import base64
        import secrets
        import shutil
        import threading
        from unittest.mock import patch
        from uuid import uuid4
        from relay import desktop_queue as queue
        project=self.root/'project'
        plugin=project/'.agents/plugins/sr-private-desktop'
        shutil.copytree(Path('integrations/antigravity-private-desktop'),plugin)
        spool=self.root/'spool'
        spool.mkdir()
        folder=tempfile.TemporaryDirectory(prefix='sr-order-')
        self.addCleanup(folder.cleanup)
        file=Path(folder.name).resolve()/'input.png'
        file.write_bytes(b'opaque bytes')
        files=dict(input=str(file),output=None)
        model='gemini-4-neon-low'
        env=dict(STAGE_RELAY_DESKTOP_SPOOL=str(spool),STAGE_RELAY_DESKTOP_KEY=secrets.token_hex(32),
                 STAGE_RELAY_DESKTOP_PROJECT_ROOT=str(project))
        def run(script,data):
            result=subprocess.run(['node',str(plugin/script)],input=json.dumps(data)+'\n',text=True,
                                  encoding='utf8',capture_output=True,check=True,timeout=5)
            return json.loads(result.stdout)
        def dispatch(project,label,ticket,cap,lease,_cancel,_stop,cid):
            lease.touch()
            hook=dict(hookEventName='PreInvocation',workspacePaths=[str(project)],cwd=str(project),
                      modelName=model,conversationId=cid,lastUserInput=f'SR-DESKTOP-ORDER-V2 {ticket} {cap}')
            def rpc(name,**args):
                return run('server.cjs',dict(id=1,method='tools/call',params=dict(name=name,arguments=args)))['result']
            admission=run('pre-invocation.cjs',hook)
            self.assertIn('native file-reading tool',admission['injectSteps'][0]['userMessage'])
            tool=dict(hook,hookEventName='PreToolUse',toolName='view_file',toolInput=dict(AbsolutePath=str(file)))
            self.assertEqual(run('return-hook.cjs',tool),{})
            modern = dict(hook,hookEventName='PreToolUse',toolCall=dict(name='read_file',args=dict(Path=str(file))))
            self.assertEqual(run('return-hook.cjs',modern),{})
            self.assertEqual(run('return-hook.cjs',dict(modern,toolCall=dict(name='read_file',args=dict(Path=str(project)))))['decision'],'deny')
            for bad in [dict(tool,toolName='run_command'),dict(tool,toolInput=dict(AbsolutePath=str(project))),
                        dict(tool,toolName='write_to_file',toolInput=dict(TargetFile=str(file),CodeContent='test'))]:
                self.assertEqual(run('return-hook.cjs',bad)['decision'],'deny')
            rpc('sr_private_result',ticket=ticket,cap=cap,answer='done')
            return hook['conversationId']
        with patch.dict(os.environ,env),patch.object(queue,'foreground_enabled',return_value=True), \
                patch.object(queue,'exact_choices',return_value=[dict(model=queue.EXACT_PREFIX+model)]), \
                patch.object(queue,'_dispatch_background',side_effect=dispatch):
            answer=queue.run('test',threading.Event(),threading.Event(),ttl=10,model=model,files=files,conversation=str(uuid4()))
            self.assertEqual(answer,'done')
            self.assertFalse(list(spool.iterdir()))
