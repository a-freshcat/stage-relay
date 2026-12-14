import json
import os
import secrets
import shutil
import subprocess
import time
import threading
from uuid import uuid4
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import test_private_orders as private_fixtures
from relay import desktop_queue
from relay.domain import Invalid


class DesktopQueueIntegration(private_fixtures.PrivateOrders):
    def test_native_final_does_not_read_another_turn(self):
        with patch("relay.desktop_queue.Path.home", return_value=self.desk.store.path.parent):
            base = self.desk.store.path.parent
            tr = base/".gemini/antigravity/brain"
            conv = str(uuid4())
            log = tr/conv/".system_generated/logs/transcript.jsonl"
            log.parent.mkdir(parents=True)
            ticket, cap, key = "1"*32, "2"*48, b"3"*32
            model = "gemini-4-neon-medium"
            (base/f"{ticket}.model-ok.json").write_bytes(desktop_queue.encode(key, dict(
                ticket=ticket, model=model, conversationId=conv)))
            first = dict(type="USER_INPUT", source="USER_EXPLICIT",
                         content=f"<USER_REQUEST>\nSR-DESKTOP-ORDER-V2 {ticket} {cap}\n</USER_REQUEST>\n")
            result = dict(type="PLANNER_RESPONSE", source="MODEL", status="DONE", model=model, content="OK")
            def save(*rows):
                log.write_text("".join(json.dumps(row)+"\n" for row in rows),encoding="utf-8")
                old=time.time()-3
                os.utime(log,(old,old))
            save(dict(first,content="previous"),dict(result,tool_calls=[{"name":"read_file"}]),first,result)
            self.assertEqual(desktop_queue._native_text(base,key,ticket,cap,model),"OK")
            save(first,dict(first,content="other"),result)
            self.assertIsNone(desktop_queue._native_text(base,key,ticket,cap,model))
            save(first,dict(result,tool_calls=[{"name":"read_file"}]),result)
            self.assertIsNone(desktop_queue._native_text(base,key,ticket,cap,model))

    def test_catalog_uses_signed_exact_model_rows(self):
        spool = self.desk.store.path.parent
        key = secrets.token_hex(32)
        env = {"STAGE_RELAY_DESKTOP_PROJECT_ROOT": str(spool), "STAGE_RELAY_DESKTOP_SPOOL": str(spool),
               "STAGE_RELAY_DESKTOP_KEY": key}
        with patch.dict(os.environ, env):
            self.assertEqual(desktop_queue.exact_choices(), [])
            p = spool/"model-catalog.json"
            p.write_bytes(desktop_queue.encode(bytes.fromhex(key), {"models": [
                {"slug":"gemini-4-hydrogen-medium","label":"Gemini 4 Hydrogen Medium"},
                {"slug":"gemini-4-neon-xhigh","label":"Gemini 4 Neon XHigh"}]}))
            self.assertEqual([m["model"] for m in desktop_queue.exact_choices()],
                             ["desktop-model:gemini-4-hydrogen-medium","desktop-model:gemini-4-neon-xhigh"])
            p.write_bytes(p.read_bytes().replace(b"hydrogen-medium",b"hydrogen-high"))
            self.assertEqual(desktop_queue.exact_choices(), [])

    def test_exact_selection_requires_native_hook_before_receipt(self):
        if not shutil.which("node"):
            self.skipTest("Node required")
        import threading
        from uuid import uuid4
        lab = self.desk.store.path.parent
        root = lab/"Workspace"
        plugin = root/".agents"/"plugins"/"fixture"
        shutil.copytree(Path(__file__).resolve().parents[1]/"integrations"/"antigravity-private-desktop",plugin)
        spool = lab/"queue"
        spool.mkdir()
        key = secrets.token_hex(32)
        wanted = "gemini-4-neon-xhigh"
        low = "gemini-4-hydrogen-medium"
        env = {"STAGE_RELAY_DESKTOP_PROJECT_ROOT": str(root), "STAGE_RELAY_DESKTOP_SPOOL": str(spool),
               "STAGE_RELAY_DESKTOP_KEY": key}
        child_env = dict(os.environ, **env)
        pre = plugin/"pre-invocation.cjs"
        cancel = threading.Event()
        stop = threading.Event()
        response = []
        identity = str(uuid4())
        def hook(model, text):
            proc = subprocess.run(["node", str(pre)], input=json.dumps({
                "hookEventName":"PreInvocation","lastUserInput":text,"workspacePaths":[str(root)],
                "cwd":str(root),"conversationId":identity,"modelName":model}),
                encoding="utf-8",stdout=subprocess.PIPE,stderr=subprocess.PIPE,
                timeout=5,check=True,env=child_env)
            return json.loads(proc.stdout)
        with patch.dict(os.environ, env):
            for m in (low,wanted):
                self.assertEqual(hook(m,"SR-DESKTOP-INSPECT-MODEL-V2")["terminationBehavior"],"terminate")
            self.assertEqual({m["model"] for m in desktop_queue.exact_choices()},
                             {desktop_queue.EXACT_PREFIX+m for m in (low,wanted)})
            def worker():
                try: response.append(desktop_queue.run("fixture private body",cancel,stop,ttl=10,model=wanted))
                except Exception as e: response.append(e)
            waiter = threading.Thread(target=worker)
            waiter.start()
            proc = subprocess.Popen(["node", str(plugin/"server.cjs")],stdin=subprocess.PIPE,
                                    stdout=subprocess.PIPE,encoding="utf-8",env=child_env)
            def rpc(name, **args):
                proc.stdin.write(json.dumps({"id":1,"method":"tools/call",
                                             "params":{"name":name,"arguments":args}})+"\n")
                proc.stdin.flush()
                return json.loads(proc.stdout.readline())["result"]
            try:
                for _ in range(100):
                    if list(spool.glob("*.request.json")): break
                    time.sleep(.02)
                row = rpc("sr_private_take")["structuredContent"]
                self.assertEqual(row["model"],wanted)
                self.assertNotIn("prompt",row)
                ids={k:row[k] for k in ("ticket","cap")}
                marker = "SR-DESKTOP-ORDER-V2 "+row["ticket"]+" "+row["cap"]
                self.assertEqual(hook(low,marker)["terminationBehavior"],"terminate")
                self.assertTrue(rpc("sr_private_result",**ids,answer="wrong model")["isError"])
                accepted=hook(wanted,marker)
                self.assertIn("fixture private body",accepted["injectSteps"][0]["userMessage"])
                self.assertTrue(rpc("sr_private_result",**ids,answer="OK")["structuredContent"]["accepted"])
                waiter.join(5)
                self.assertEqual(response,["OK"])
            finally:
                cancel.set()
                waiter.join(5)
                proc.stdin.close()
                proc.wait(timeout=5)
                proc.stdout.close()

    def test_invalid_pairing_does_not_switch_to_legacy(self):
        del self.desk._ag_catalog
        del self.desk._antigravity
        loop = Mock()
        self.desk.panel.antigravity_loop = loop
        (self.desk.store.path.parent / "desktop-pairing.json").write_text("{}")
        with patch.object(desktop_queue, "enabled", return_value=False):
            with self.assertRaisesRegex(Invalid, "配对已失效"):
                self.desk._ag_catalog()
            with self.assertRaisesRegex(Invalid, "不允许使用旧桌面入口"):
                self.desk._antigravity("", "fixture", "legacy-model", threading.Event())
            loop.connect.assert_not_called()

    def test_bound_desktop_never_offers_the_project_default(self):
        del self.desk._ag_catalog
        del self.desk._antigravity
        with patch.object(desktop_queue, "enabled", return_value=True), patch.object(
            desktop_queue, "exact_choices", return_value=[]
        ), patch.object(desktop_queue, "run") as run:
            with self.assertRaisesRegex(Invalid, "没有已校验的模型"):
                self.desk._ag_catalog()
            with self.assertRaisesRegex(Invalid, "请指定 Antigravity 桌面模型"):
                self.desk._antigravity("", "fixture", desktop_queue.MODEL, threading.Event())
            run.assert_not_called()

    def test_confirmed_order_roundtrip_via_node(self):
        if not shutil.which("node"):
            self.skipTest("Node required")
        del self.desk._ag_catalog
        del self.desk._antigravity
        self.desk.panel.antigravity_loop = SimpleNamespace(
            connect=lambda: SimpleNamespace(models=lambda: []),
            model_refusal=lambda *_args, **_kw: None,
        )
        plugin = (Path(__file__).resolve().parents[1] / "integrations" /
                  "antigravity-private-desktop" / "server.cjs")
        spool = self.desk.store.path.parent / "spool"
        spool.mkdir()
        workspace = self.desk.store.path.parent / "Workspace"
        local = workspace / ".agents" / "plugins" / "sr-private-desktop" / "server.cjs"
        local.parent.mkdir(parents=True)
        shutil.copyfile(plugin, local)
        for name in ("pre-invocation.cjs", "model-proof.cjs"):
            shutil.copyfile(plugin.with_name(name), local.with_name(name))
        plugin = local
        wrong_root = workspace.parent / "Other"
        wrong_root.mkdir()
        env = {"STAGE_RELAY_DESKTOP_PROJECT_ROOT": str(workspace), "STAGE_RELAY_DESKTOP_SPOOL": str(spool),
               "STAGE_RELAY_DESKTOP_KEY": secrets.token_hex(32)}
        managers = []

        def launch(override=None):
            config = dict(os.environ, **env)
            config.update(override or {})
            p = subprocess.Popen(["node", str(plugin)], stdin=subprocess.PIPE,
                                 stdout=subprocess.PIPE, text=True, env=config, encoding="utf-8")
            managers.append(p)

            def rpc(name, **arguments):
                p.stdin.write(json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                          "params": dict(name=name, arguments=arguments)}) + "\n")
                p.stdin.flush()
                return json.loads(p.stdout.readline())["result"]
            return rpc

        try:
            with patch.dict(os.environ, env), patch("relay.agy.models", return_value=[]):
                right = launch()
                wrong = launch({"STAGE_RELAY_DESKTOP_KEY": secrets.token_hex(32)})
                wrong_project = launch({"STAGE_RELAY_DESKTOP_PROJECT_ROOT": str(wrong_root)})
                slug = "gemini-4-hydrogen-medium"
                picked = desktop_queue.EXACT_PREFIX + slug
                identity = str(uuid4())
                def hook(last_user_input):
                    return json.loads(subprocess.run(
                        ["node", str(plugin.with_name("pre-invocation.cjs"))],
                        input=json.dumps(dict(hookEventName="PreInvocation", lastUserInput=last_user_input,
                                              workspacePaths=[str(workspace)], cwd=str(workspace),
                                              conversationId=identity, modelName=slug)),
                        env=dict(os.environ, **env), encoding="utf-8", capture_output=True,
                        timeout=5, check=True).stdout)
                hook("SR-DESKTOP-INSPECT-MODEL-V2")
                order = self.send(operation="new", worker="antigravity", task="Answer only OK.",
                                  model=picked, request="desktop-approved")["id"]
                self.assertFalse(right("sr_private_take")["structuredContent"]["pending"])
                approval = dict(operation="approve", binding=self.binding, request="desktop-approved",
                                model=picked)
                self.desk.control(approval)
                for _ in range(100):
                    if list(spool.glob("*.request.json")):
                        break
                    time.sleep(.02)
                self.assertFalse(wrong("sr_private_take")["structuredContent"]["pending"])
                self.assertTrue(wrong_project("sr_private_take")["isError"])
                job = right("sr_private_take")["structuredContent"]
                self.assertNotIn("prompt", job)
                self.assertEqual(job["model"], slug)
                packet = hook("SR-DESKTOP-ORDER-V2 " + job["ticket"] + " " + job["cap"])
                delivered = packet["injectSteps"][0]["userMessage"]
                self.assertIn("Answer only OK.", delivered)
                self.assertNotIn(self.host["sessions"][0]["workspace"], delivered)
                self.assertFalse(right("sr_private_take")["structuredContent"]["pending"])
                self.assertTrue(right("sr_private_result", ticket=job["ticket"],
                                      cap="0"*48, answer="OK")["isError"])
                self.assertTrue(right("sr_private_result", ticket=job["ticket"],
                                      cap=job["cap"], answer="OK")["structuredContent"]["accepted"])
                self.assertEqual(self.wait_answer(order)["result"], "OK")
                self.assertEqual(list(spool.glob("*.request.json")), [])
                self.assertEqual(list(spool.glob("*.claim")), [])
        finally:
            self.desk.stop.set()
            for p in managers:
                p.stdin.close()
                p.wait(timeout=5)
                p.stdout.close()
