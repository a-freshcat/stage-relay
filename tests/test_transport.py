import base64
import http.client
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from relay.domain import Store
from relay.httpd import PanelServer
from relay.presence import presence_path


ROOT = Path(__file__).resolve().parent.parent


class Transport(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="test-state-", dir=ROOT / "qa")
        self.addCleanup(self.temp.cleanup)
        assert Path(self.temp.name).resolve().is_relative_to((ROOT / "qa").resolve())
        self.store = Store(Path(self.temp.name) / "state.sqlite3")
        self.server = PanelServer(("127.0.0.1", 0), self.store, connection_home=Path(self.temp.name) / "fake-home")
        self.addCleanup(self.server.server_close)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self.stop_server)
        self.port = self.server.server_port
        _, _, headers = self.http("GET", "/")
        self.cookie = headers["Set-Cookie"].split(";")[0]
        self.p = self.store.apply("project_create", {"title":"接口联调", "goal":"验证真实 HTTP 与 MCP stdio 的跨会话交接", "workspace":self.temp.name})

    def stop_server(self):
        self.server.shutdown()
        self.thread.join(timeout=3)

    def http(self, method, path, value=None, headers=None):
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        body = json.dumps(value).encode() if value is not None else None
        connection.request(method,path,body,headers or {})
        response = connection.getresponse()
        status, data, headers = response.status, response.read(), dict(response.getheaders())
        connection.close()
        return status, data, headers

    def user(self, action, **args):
        return self.http("POST","/api/action",{"action":action,"args":{"project_id":self.p["id"],**args}}, {"Cookie":self.cookie,"Content-Type":"application/json","X-Relay-Client":"panel"})

    def agent_http(self, action, args=None, agent="deepseek"):
        return self.http("POST","/bridge",{"action":action,"args":args or {}},{"Content-Type":"application/json","Authorization":"Bearer "+self.server.credentials[agent]})

    def bridge_command(self, agent, data_dir=None):
        executable = os.environ.get("RELAY_TEST_BRIDGE_EXE")
        command = [executable] if executable else [sys.executable, str(ROOT / "bridge.py")]
        return command + ["--agent", agent, "--port", str(self.port), "--data-dir", data_dir or self.temp.name]

    def mcp(self, agent, calls, env=None):
        requests = [
            {"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-11-25","capabilities":{},"clientInfo":{"name":"relay-test","version":"1"}}},
            {"jsonrpc":"2.0","method":"notifications/initialized"},
        ]
        requests.extend({"jsonrpc":"2.0","id":n+2,"method":"tools/call","params":{"name":name,"arguments":args}} for n,(name,args) in enumerate(calls))
        completed = subprocess.run(self.bridge_command(agent), input="\n".join(json.dumps(r) for r in requests)+"\n", text=True,encoding="utf-8",capture_output=True,timeout=20,cwd=ROOT,env=env)
        self.assertEqual(completed.returncode,0,completed.stderr)
        responses = [json.loads(line) for line in completed.stdout.splitlines()]
        self.assertEqual(len(responses),len(calls)+1)
        return responses[1:]

    def test_bridge_exits_without_opening_tools_for_an_offline_store(self):
        other_store = Path(self.temp.name) / "offline"
        other_store.mkdir()
        marker = presence_path(other_store, self.port)
        # An old marker for a running PID must expire, and a fresh marker for a
        # dead PID must also fail closed. The real server uses a different store.
        for entry in (None, {"pid": os.getpid(), "instance": "expired"},
                      {"pid": 0x7FFF_FFFF, "instance": "crashed"}):
            if entry:
                marker.write_text(json.dumps(entry), encoding="utf-8")
                if entry["instance"] == "expired":
                    os.utime(marker, (1, 1))
            with subprocess.Popen(self.bridge_command("codex", str(other_store)), stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, cwd=ROOT) as child:
                try:
                    self.assertEqual(child.wait(timeout=7), 0)
                    self.assertEqual(child.stdout.read(), b"")
                    self.assertEqual(child.stderr.read(), b"")
                finally:
                    if child.poll() is None:
                        child.kill()

    def test_idle_mcp_bridge_releases_process_when_panel_stops(self):
        with subprocess.Popen(self.bridge_command("codex"), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, text=True, encoding="utf-8", cwd=ROOT) as child:
            try:
                child.stdin.write('{"jsonrpc":"2.0","id":1,"method":"initialize"}\n')
                child.stdin.flush()
                replies = []
                reader = threading.Thread(target=lambda: replies.append(child.stdout.readline()), daemon=True)
                reader.start()
                reader.join(timeout=7)
                self.assertFalse(reader.is_alive())
                self.assertEqual(json.loads(replies[0])["result"]["serverInfo"]["name"], "stage-relay")
                self.stop_server()
                self.assertEqual(child.wait(timeout=6), 0)
            finally:
                if child.poll() is None:
                    child.kill()

    def test_mcp_inbox_bypasses_inherited_http_proxy(self):
        requests = []

        class Proxy(BaseHTTPRequestHandler):
            def do_POST(self):
                requests.append(self.path)
                self.send_response(502)
                self.end_headers()
                self.wfile.write(b"Proxy rejected local request")

            def log_message(self, *args):
                pass

        with ThreadingHTTPServer(("127.0.0.1", 0), Proxy) as proxy:
            thread = threading.Thread(target=proxy.serve_forever, daemon=True)
            thread.start()
            try:
                env = {key: value for key, value in os.environ.items() if not key.lower().endswith("_proxy")}
                env.update(HTTP_PROXY=f"http://127.0.0.1:{proxy.server_port}", NO_PROXY="example.invalid")
                reply, = self.mcp("codex", [("relay_inbox", {})], env=env)
                self.assertFalse(reply["result"]["isError"], reply["result"]["content"])
                self.assertEqual(requests, [])
            finally:
                proxy.shutdown()
                thread.join(timeout=3)

    def test_ui_api_requires_cookie_origin_and_header(self):
        self.assertEqual(self.http("GET","/api/state")[0],403)
        self.assertEqual(self.http("GET","/api/state",headers={"Cookie":self.cookie,"Origin":"https://evil.example"})[0],403)
        self.assertEqual(self.http("POST","/api/action",{"action":"pause","args":{}},{"Cookie":self.cookie,"Content-Type":"application/json"})[0],403)
        self.assertEqual(self.http("GET","/api/state",headers={"Cookie":self.cookie})[0],200)

    def test_bridge_cannot_resolve_or_impersonate(self):
        self.assertEqual(self.agent_http("resolve",{"actor":"user"})[0],403)
        self.assertEqual(self.http("POST","/bridge",{}, {"Content-Type":"application/json"})[0],403)
        self.assertEqual(self.http("GET","/api/state",headers={"Host":"evil.example","Cookie":self.cookie})[0],403)

    def test_rejected_post_returns_complete_forbidden_response(self):
        # An early close with unread request bytes can reset TCP on Windows,
        # hiding the intended 403 from the client instead of returning it.
        for _ in range(12):
            status,data,_=self.http('POST','/api/action',{'action':'pause','args':{},'padding':'x'*131072},{'Cookie':self.cookie,'Content-Type':'application/json'})
            self.assertEqual(status,403)
            self.assertIn('error',json.loads(data))

    def test_full_subprocess_mcp_handoff(self):
        self.user('assign',assignments={'planner':'codex','executor':'deepseek','reporter':'antigravity'})
        status,data,_ = self.user("task_create",title="实现接口",owner="deepseek",acceptance="测试命令与结果可核对")
        self.assertEqual(status,200)
        task_id=json.loads(data)["result"]["id"]
        self.assertEqual(self.user("dispatch")[0],200)
        report={"project_id":self.p["id"],"task_id":task_id,"status":"review","evidence":"测试客户端模拟：API 差异与测试结果已提交。"}
        replies=self.mcp("deepseek",[("relay_inbox",{}),("relay_report",report)])
        self.assertFalse(replies[-1]["result"]["isError"])
        inbox=json.loads(replies[0]["result"]["content"][0]["text"])
        self.assertEqual(inbox["projects"][0]["tasks"][0]["status"],"queued")
        review={"project_id":self.p["id"],"task_id":task_id,"approved":True,"evidence":"测试客户端模拟：独立核对通过。"}
        reply=self.mcp("codex",[("relay_review",review)])[0]
        self.assertFalse(reply["result"]["isError"])
        self.assertEqual(self.user("summary_request")[0],200)
        reply=self.mcp("antigravity",[("relay_submit_summary",{"project_id":self.p["id"],"body":"测试客户端模拟：完整交接完成。"})])[0]
        self.assertFalse(reply["result"]["isError"])
        self.assertEqual(self.store.snapshot()["projects"][0]["summary"]["actor"],"antigravity")

    def test_stage_summary_tools_carry_the_scope_through_mcp(self):
        """`issue_id` and `stage_id` must reach the store, not be swallowed."""
        self.user("assign",assignments={"planner":"codex","executor":"deepseek",
                                       "reporter":"antigravity"})
        status,data,_=self.user("task_create",title="阶段板块",owner="deepseek",
                                acceptance="测试可核对")
        task_id=json.loads(data)["result"]["id"]
        self.user("dispatch")
        self.mcp("deepseek",[("relay_report",{"project_id":self.p["id"],"task_id":task_id,
                                             "status":"review","evidence":"提交检查结果"})])
        self.mcp("codex",[("relay_review",{"project_id":self.p["id"],"task_id":task_id,
                                          "approved":True,"evidence":"独立核对通过"})])
        status,data,_=self.user("issue_create",title="阶段一",body="问题",
                                members=["codex","deepseek"],
                                options=[{"title":"A","detail":"a"},{"title":"B","detail":"b"}])
        issue=json.loads(data)["result"]
        self.user("resolve",issue_id=issue["id"],choice=issue["options"][0]["id"])
        # The supervisor asks for one stage, not the whole project.
        asked=self.mcp("codex",[("relay_request_summary",{"project_id":self.p["id"],
                                                          "issue_id":issue["id"]})])[0]
        self.assertFalse(asked["result"]["isError"],asked)
        stage=json.loads(asked["result"]["content"][0]["text"])
        self.assertEqual(stage["issue_id"],issue["id"])
        self.assertEqual(stage["revision"],1)
        # The reporter answers against that stage id.
        replied=self.mcp("antigravity",[("relay_stage_summary",{
            "project_id":self.p["id"],"stage_id":stage["id"],"body":"阶段一完成"} )])[0]
        self.assertFalse(replied["result"]["isError"],replied)
        stages=self.store.snapshot()["projects"][0]["stages"]
        self.assertEqual([s["status"] for s in stages],["submitted"])
        # The persisted record is readable as a whole, with the body, through MCP.
        listing=self.mcp("antigravity",[("relay_stages",{"project_id":self.p["id"]})])[0]
        self.assertFalse(listing["result"]["isError"],listing)
        view=json.loads(listing["result"]["content"][0]["text"])
        self.assertEqual(view["total"],1)
        self.assertEqual(view["stages"][0]["body"],"阶段一完成")
        self.assertEqual(view["pending_stages"],[])

    def test_a_supervisor_who_reports_records_a_stage_in_one_mcp_call(self):
        """The combined role must have a working path, not only a hint."""
        self.user("assign",assignments={"planner":"codex","executor":"deepseek",
                                       "reporter":"codex"})
        status,data,_=self.user("task_create",title="兼任板块",owner="deepseek",
                                acceptance="可核对")
        task_id=json.loads(data)["result"]["id"]
        self.user("dispatch")
        self.mcp("deepseek",[("relay_report",{"project_id":self.p["id"],"task_id":task_id,
                                             "status":"review","evidence":"提交结果"})])
        self.mcp("codex",[("relay_review",{"project_id":self.p["id"],"task_id":task_id,
                                          "approved":True,"evidence":"核对通过"})])
        status,data,_=self.user("issue_create",title="兼任阶段",body="问题",
                                members=["codex","deepseek"],
                                options=[{"title":"A","detail":"a"},{"title":"B","detail":"b"}])
        issue=json.loads(data)["result"]
        self.user("resolve",issue_id=issue["id"],choice=issue["options"][0]["id"])
        # No body: the call is refused with a message that says what is missing.
        empty=self.mcp("codex",[("relay_request_summary",{"project_id":self.p["id"],
                                                         "issue_id":issue["id"]})])[0]
        self.assertTrue(empty["result"]["isError"],empty)
        self.assertIn("body",empty["result"]["content"][0]["text"])
        # With the body it becomes the stage record itself.
        done=self.mcp("codex",[("relay_request_summary",{
            "project_id":self.p["id"],"issue_id":issue["id"],
            "body":"兼任监督直接写下的阶段说明"})])[0]
        self.assertFalse(done["result"]["isError"],done)
        stage=json.loads(done["result"]["content"][0]["text"])
        self.assertEqual(stage["status"],"submitted")
        self.assertTrue(stage["self_submitted"])
        saved=self.store.snapshot()["projects"][0]["stages"]
        self.assertEqual(saved[0]["body"],"兼任监督直接写下的阶段说明")

    def test_the_reporter_records_a_stage_from_the_issue_alone(self):
        """A request the reporter cannot receive must not be a prerequisite."""
        self.user("assign",assignments={"planner":"codex","executor":"deepseek",
                                       "reporter":"antigravity"})
        status,data,_=self.user("issue_create",title="无板块阶段",body="讨论",
                                members=["codex","deepseek"],
                                options=[{"title":"A","detail":"a"},{"title":"B","detail":"b"}])
        issue=json.loads(data)["result"]
        self.user("resolve",issue_id=issue["id"],choice=issue["options"][0]["id"])
        replied=self.mcp("antigravity",[("relay_stage_summary",{
            "project_id":self.p["id"],"issue_id":issue["id"],"body":"直接按议题汇总"} )])[0]
        self.assertFalse(replied["result"]["isError"],replied)
        stage=json.loads(replied["result"]["content"][0]["text"])
        self.assertEqual((stage["issue_id"],stage["status"]),(issue["id"],"submitted"))
        # A second direct call is refused rather than silently adding a revision.
        again=self.mcp("antigravity",[("relay_stage_summary",{
            "project_id":self.p["id"],"issue_id":issue["id"],"body":"再来一次"} )])[0]
        self.assertTrue(again["result"]["isError"],again)
        self.assertEqual(len(self.store.snapshot()["projects"][0]["stages"]),1)

    def test_on_demand_reads_work_over_mcp(self):
        status, data, _ = self.user("task_create", title="按需读取", owner="deepseek",
                                    acceptance="证据可完整取回")
        self.assertEqual(status, 200)
        task_id = json.loads(data)["result"]["id"]
        self.assertEqual(self.user("dispatch")[0], 200)
        self.mcp("deepseek", [("relay_report", {"project_id": self.p["id"], "task_id": task_id,
                                                "status": "review",
                                                "evidence": "完整证据正文：" + "细节" * 300})])
        replies = self.mcp("deepseek", [
            ("relay_rules", {}),
            ("relay_project", {"project_id": self.p["id"]}),
            ("relay_task", {"project_id": self.p["id"], "task_id": task_id}),
            ("relay_message", {"project_id": self.p["id"], "message_id": self.message_id()}),
            ("relay_inbox", {"full": True}),
            ("relay_list", {"project_id": self.p["id"], "kind": "chat", "limit": 1}),
        ])
        self.assertFalse(replies[0]["result"]["isError"], replies[0])
        self.assertIn("身份与工具", json.loads(replies[0]["result"]["content"][0]["text"])["text"])
        project = json.loads(replies[1]["result"]["content"][0]["text"])
        self.assertEqual(project["tasks"][0]["id"], task_id)
        task = json.loads(replies[2]["result"]["content"][0]["text"])
        self.assertIn("完整证据正文", task["evidence"])
        message = json.loads(replies[3]["result"]["content"][0]["text"])
        self.assertEqual(message["body"], "跨会话读取单条消息")
        full = json.loads(replies[4]["result"]["content"][0]["text"])
        self.assertEqual(full["from_seq"], 0)
        page = json.loads(replies[5]["result"]["content"][0]["text"])
        self.assertEqual(page["returned"], 1)
        self.assertIn("next_offset", page)
        # Another member's project is refused rather than silently returned.
        other = self.mcp("antigravity", [("relay_task", {"project_id": self.p["id"], "task_id": task_id})])[0]
        self.assertTrue(other["result"]["isError"], other)

    def message_id(self):
        status, data, _ = self.user("project_message", body="跨会话读取单条消息")
        self.assertEqual(status, 200)
        return json.loads(data)["result"]["id"]

    def test_project_chat_across_panel_bridge_and_mcp(self):
        status,data,_=self.user("project_message",body="先在项目群聊里交接")
        self.assertEqual(status,200)
        self.assertEqual(json.loads(data)["result"]["actor"],"user")
        status,_,_=self.agent_http("project_message",{"project_id":self.p["id"],"body":"成员通过协作桥回复"})
        self.assertEqual(status,200)
        reply=self.mcp("deepseek",[("relay_project_message",{"project_id":self.p["id"],"body":"通过 MCP 工具回复"})])[0]
        self.assertFalse(reply["result"]["isError"],reply)
        chat=self.store.snapshot()["projects"][0]["chat"]
        self.assertEqual([m["body"] for m in chat],["先在项目群聊里交接","成员通过协作桥回复","通过 MCP 工具回复"])

    def test_close_and_cleanup_endpoints(self):
        headers={"Cookie":self.cookie,"Content-Type":"application/json","X-Relay-Client":"panel"}
        self.assertEqual(self.user("task_create",title="待执行板块",owner="deepseek",acceptance="不做也不能自行完成")[0],200)
        self.assertEqual(self.user("dispatch")[0],200)
        status,body,_=self.http("POST","/api/project/close",{"project_id":self.p["id"],"retention_days":2},headers)
        self.assertEqual(status,200)
        payload=json.loads(body)
        self.assertTrue(payload["result"]["closed"])
        self.assertEqual(payload["result"]["tasks"][0]["status"],"cancelled")
        self.assertIn("plan",payload)
        status,body,_=self.http("GET",f"/api/cleanup/preview?project={self.p['id']}",headers={"Cookie":self.cookie})
        self.assertEqual(status,200)
        preview=json.loads(body)
        self.assertIn("items",preview)
        self.assertEqual(self.http("POST","/api/cleanup/execute",{"project_id":self.p["id"]},headers)[0],400)
        self.assertEqual(self.http("POST","/api/cleanup/execute",{"project_id":self.p["id"],"confirm":True},headers)[0],400)
        status,body,_=self.http("POST","/api/cleanup/execute",{"project_id":self.p["id"],"plan_id":preview["id"],"confirm":True},headers)
        self.assertEqual(status,200)
        self.assertIn("moved",json.loads(body))
        self.assertEqual(self.user("dispatch")[0],400)

    def test_subprocess_tool_errors_remain_valid_json(self):
        replies=self.mcp("deepseek",[("relay_resolve",{}),("relay_report",{"actor":"user"})])
        self.assertTrue(all(r["result"]["isError"] for r in replies))

    def test_export_attachments_and_static_containment(self):
        upload={"name":"检查依据.txt","data":base64.b64encode(b"evidence").decode()}
        status,data,_=self.http("POST","/api/upload",upload,{"Cookie":self.cookie,"Content-Type":"application/json","X-Relay-Client":"panel"})
        self.assertEqual(status,200)
        file_id=json.loads(data)["id"]
        status,content,headers=self.http("GET",f"/files/{file_id}",headers={"Cookie":self.cookie})
        self.assertEqual((status,content),(200,b"evidence"))
        self.assertTrue(headers["Content-Disposition"].startswith("attachment;"))
        self.assertEqual(self.http("GET","/../relay/domain.py")[0],404)
        status,body,_=self.http("GET",f"/api/export?project={self.p['id']}",headers={"Cookie":self.cookie})
        self.assertEqual(status,200)
        self.assertIn("接口联调",body.decode("utf-8"))

    def test_panel_can_open_a_saved_image_from_its_bound_codex_conversation(self):
        from relay.codex import CodexHost
        session = "native-image-test"
        workspace = Path(self.temp.name).resolve()
        image = workspace / "proof.png"
        contents = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAACklEQVR4nGNgAAAAAgABSK+kcQAAAABJRU5ErkJggg==")
        image.write_bytes(contents)
        runtime = self.server.runtime
        runtime.poll("codex", {"sessions": [{"id": session, "workspace": str(workspace)}]})
        runtime.bind(self.p["id"], "codex", session)
        with self.store.connect() as db:
            db.execute("INSERT INTO codex_threads VALUES(?,?,?)", (session, "codex", str(workspace)))
        host = CodexHost.__new__(CodexHost)
        host.agent, host.server, host.seq = "codex", self.server, {}
        host.sessions = {session: {"workspace": str(workspace)}}
        host._notification({"method": "item/completed", "params": {"threadId": session, "item": {
            "id": "image-1", "type": "imageGeneration", "status": "completed", "savedPath": str(image),
        }}})
        entry, = runtime.snapshot()["images"]
        route = f"/api/native/codex/image?project={self.p['id']}&agent=codex&session={session}&seq={entry['seq']}"
        self.assertEqual(self.http("GET", route)[0], 403)
        status, data, headers = self.http("GET", route, headers={"Cookie": self.cookie})
        self.assertEqual((status, data, headers["Content-Type"]), (200, contents, "image/png"))
        self.assertEqual(self.http("GET", route.replace(self.p["id"], "other"), headers={"Cookie": self.cookie})[0], 400)
        screenshot = workspace / "review preview.png"
        screenshot.write_bytes(contents)
        host._notification({"method": "item/completed", "params": {"threadId": session, "item": {
            "id": "message-1", "type": "agentMessage", "text": "完成了 [视频](review.mp4) · [预览](<review preview.png>)。",
        }}})
        candidate = next(e for e in runtime.snapshot()["images"] if e["name"] == screenshot.name)
        self.assertEqual(runtime.generated_image(self.p["id"], "codex", session, candidate["seq"]), screenshot)

    def test_mcp_resolves_uploaded_attachment_for_the_authorized_message(self):
        headers = {"Cookie": self.cookie, "Content-Type": "application/json", "X-Relay-Client": "panel"}
        raw = b"local attachment contents"
        status, body, _ = self.http("POST", "/api/upload", {
            "name": "参考资料.txt", "data": base64.b64encode(raw).decode(), "project_id": self.p["id"],
        }, headers)
        self.assertEqual(status, 200)
        file_id = json.loads(body)["id"]
        status, body, _ = self.user("project_message", body="请读取原件",
                                    mentions=["deepseek"], attachments=[{"id": file_id}])
        self.assertEqual(status, 200, body.decode("utf-8"))
        message = json.loads(body)["result"]
        args = {"project_id": self.p["id"], "message_id": message["id"]}
        ok, wrong = [r["result"] for r in self.mcp("deepseek", [
            ("relay_attachments", args), ("relay_attachments", {**args, "message_id": "missing"}),
        ])]
        self.assertFalse(ok["isError"], ok)
        attachment, = json.loads(ok["content"][0]["text"])["attachments"]
        self.assertEqual(attachment["name"], "参考资料.txt")
        self.assertEqual(attachment["mime_type"], "text/plain")
        self.assertEqual(Path(attachment["local_path"]), Path(self.temp.name) / "uploads" / file_id)
        self.assertEqual(Path(attachment["local_path"]).read_bytes(), raw)
        self.assertTrue(wrong["isError"])
        denied, = self.mcp("antigravity", [("relay_attachments", args)])
        self.assertTrue(denied["result"]["isError"])
        other = self.store.apply("project_create", {"title": "另一项目", "goal": "边界", "workspace": self.temp.name})
        self.assertEqual(self.user("project_message", project_id=other["id"], body="跨项目",
                                   attachments=[{"id": file_id}])[0], 400)
        from relay.brief import brief
        wake = brief(self.store.read_project("deepseek", self.p["id"]), "deepseek",
                     "project_message", "user", {"message_id": message["id"]})
        self.assertEqual(wake["attachment_reader"]["arguments"], args)

    def test_bad_input_does_not_stop_server(self):
        self.assertEqual(self.user("issue_create",title="x",body="x",options=[42])[0],400)
        self.assertEqual(self.http("GET","/api/health")[0],200)

    def test_test_environment_never_launches_real_apps(self):
        status,body,_=self.http("POST","/api/application/open",{"agent_id":"codex"},{"Cookie":self.cookie,"Content-Type":"application/json","X-Relay-Client":"panel"})
        self.assertEqual(status,200)
        self.assertFalse(json.loads(body)["opened"])

    def test_authorization_flow_and_revocation(self):
        headers={"Cookie":self.cookie,"Content-Type":"application/json","X-Relay-Client":"panel"}
        status,body,_=self.http("POST","/api/connection/prepare",{"agent_id":"deepseek"},headers)
        self.assertEqual(status,400)  # Absent DSH profile is detected without writing.
        status,body,_=self.http("POST","/api/connection/prepare",{"agent_id":"codex"},headers)
        self.assertEqual(status,200)
        plan=json.loads(body)
        self.assertEqual(self.http("POST","/api/connection/commit",{"plan_id":plan["plan_id"],"consent":False},headers)[0],400)
        status,body,_=self.http("POST","/api/connection/commit",{"plan_id":plan["plan_id"],"consent":True},headers)
        self.assertEqual(status,200)
        self.assertTrue(json.loads(body)["configured"])
        agent=self.store.snapshot()["agents"][0]
        self.assertIsNone(agent["last_seen"])  # Configuration is not a native application response.
        self.assertEqual(self.agent_http("inbox",agent="codex")[0],200)
        status,body,_=self.http("POST","/api/connection/prepare",{"agent_id":"codex","remove":True},headers)
        self.assertEqual(status,200)
        self.http("POST","/api/connection/commit",{"plan_id":json.loads(body)["plan_id"],"consent":True},headers)
        self.assertEqual(self.agent_http("inbox",agent="codex")[0],403)


    def test_an_authorized_member_is_repointed_at_the_running_bridge(self):
        """The tool list comes from the bridge binary, so its path must follow us."""
        headers={"Cookie":self.cookie,"Content-Type":"application/json","X-Relay-Client":"panel"}
        status,body,_=self.http("POST","/api/connection/prepare",{"agent_id":"codex"},headers)
        plan=json.loads(body)
        self.assertEqual(self.http("POST","/api/connection/commit",
                                   {"plan_id":plan["plan_id"],"consent":True},headers)[0],200)
        target=Path(self.temp.name)/"fake-home/.codex/config.toml"        # Simulate an upgrade: the journal still names a package that is gone.
        old=str(Path(self.temp.name)/"old-package/StageRelayBridge.exe")
        self.server.connections.owned["codex"]["entry"]["command"]=old
        written=target.read_text(encoding="utf-8")
        self.assertNotIn(old,written)
        self.store.apply("setup_record",{"agent_id":"codex","configured":True,
                                         "path":str(target)},"user")
        moved=self.server.repoint_bridges()
        self.assertEqual([m["agent"] for m in moved],["codex"])
        self.assertTrue(moved[0]["repointed"])
        self.assertNotIn(old,target.read_text(encoding="utf-8"))
        # Running it again is a no-op: the entry already names this package.
        self.assertEqual(self.server.repoint_bridges(),[])


if __name__ == "__main__":
    unittest.main()
