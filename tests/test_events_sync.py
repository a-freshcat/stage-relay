"""Tests for Step 3: /api/events incremental long-polling, scope classification, and instant wake."""

from __future__ import annotations

import json
import tempfile
import threading
import time
import unittest
from http.client import HTTPConnection
from pathlib import Path

from relay.domain import Store
from relay.httpd import PanelServer


class IncrementalEventsApiTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.ws = self.root / "ws"
        self.ws.mkdir()
        self.store = Store(self.root / "workspace.sqlite3")
        self.server = PanelServer(("127.0.0.1", 0), self.store, connection_home=self.root / "home")
        self.port = self.server.server_port
        self.thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        self.thread.start()
        self.cookie = self._panel_cookie()
        self.project = self.store.apply(
            "project_create",
            {
                "title": "增量同步测试",
                "goal": "验证长轮询与局部作用域。",
                "workspace": str(self.ws),
                "assignments": {"planner": "codex", "executor": "deepseek", "reporter": "codex"},
            },
        )
        self.pid = self.project["id"]

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=3)
        self.tmp.cleanup()

    def _panel_cookie(self):
        conn = HTTPConnection("127.0.0.1", self.port, timeout=5)
        try:
            conn.request("GET", "/", headers={"Host": f"127.0.0.1:{self.port}"})
            resp = conn.getresponse()
            resp.read()
            raw = resp.getheader("Set-Cookie") or ""
            return raw.split(";", 1)[0]
        finally:
            conn.close()

    def _get(self, path, timeout=8):
        conn = HTTPConnection("127.0.0.1", self.port, timeout=timeout)
        try:
            conn.request(
                "GET",
                path,
                headers={"Host": f"127.0.0.1:{self.port}", "Cookie": self.cookie},
            )
            resp = conn.getresponse()
            body = json.loads(resp.read().decode("utf-8"))
            return resp.status, body
        finally:
            conn.close()

    def _post_action(self, action, args):
        conn = HTTPConnection("127.0.0.1", self.port, timeout=5)
        try:
            payload = json.dumps({"action": action, "args": args}).encode("utf-8")
            conn.request(
                "POST",
                "/api/action",
                body=payload,
                headers={
                    "Host": f"127.0.0.1:{self.port}",
                    "Origin": f"http://127.0.0.1:{self.port}",
                    "Cookie": self.cookie,
                    "X-Relay-Client": "panel",
                    "Content-Type": "application/json",
                },
            )
            resp = conn.getresponse()
            return resp.status, json.loads(resp.read().decode("utf-8"))
        finally:
            conn.close()

    def test_idle_and_incremental_events_and_scopes(self):
        status, initial = self._get("/api/state")
        self.assertEqual(status, 200)
        self.assertTrue(initial["runtime_hash"])
        self.assertTrue(initial["activity_hash"])
        seq0 = initial["revision"]

        # Idle query with matching hashes returns compact changed=False without full state.
        st_idle, idle = self._get(
            f"/api/events?after={seq0}&runtime={initial['runtime_hash']}&activity={initial['activity_hash']}&wait=0"
        )
        self.assertEqual(st_idle, 200)
        self.assertFalse(idle["changed"])
        self.assertEqual(idle["events"], [])
        self.assertNotIn("state", idle)

        # Create + dispatch task -> progress event triggers board/progress/members/timeline scopes.
        task = self.store.apply(
            "task_create",
            {"project_id": self.pid, "title": "增量看板任务", "owner": "deepseek", "acceptance": "ok"},
        )
        self.store.apply("dispatch", {"project_id": self.pid})
        st1, ev1 = self._get(f"/api/events?after={seq0}&runtime={initial['runtime_hash']}&wait=0")
        self.assertEqual(st1, 200)
        self.assertTrue(ev1["changed"])
        self.assertGreater(ev1["seq"], seq0)
        self.assertIn("board", ev1["scopes"])
        self.assertIn("progress", ev1["scopes"])
        self.assertIn("state", ev1)

        # Chat message triggers chat/board/timeline scopes without full rebuild.
        seq1 = ev1["seq"]
        rt1 = ev1["runtime_hash"]
        self.store.apply("project_message", {"project_id": self.pid, "body": "讨论 增量看板任务 进度"})
        st2, ev2 = self._get(f"/api/events?after={seq1}&runtime={rt1}&wait=0")
        self.assertEqual(st2, 200)
        self.assertTrue(ev2["changed"])
        self.assertIn("chat", ev2["scopes"])
        self.assertIn("board", ev2["scopes"])
        self.assertNotIn("full", ev2["scopes"])

    def test_long_poll_wakes_immediately_on_mutation(self):
        _, initial = self._get("/api/state")
        seq0 = initial["revision"]
        rt0 = initial["runtime_hash"]
        act0 = initial["activity_hash"]

        holder = {}

        def waiter():
            t0 = time.monotonic()
            status, body = self._get(
                f"/api/events?after={seq0}&runtime={rt0}&activity={act0}&wait=6",
                timeout=10,
            )
            holder["elapsed"] = time.monotonic() - t0
            holder["status"] = status
            holder["body"] = body

        t = threading.Thread(target=waiter)
        t.start()
        time.sleep(0.15)
        st_post, _ = self._post_action("project_message", {"project_id": self.pid, "body": "即时唤醒测试"})
        self.assertEqual(st_post, 200)
        t.join(timeout=4)
        self.assertFalse(t.is_alive())
        self.assertEqual(holder["status"], 200)
        self.assertTrue(holder["body"]["changed"])
        self.assertLess(holder["elapsed"], 2.5, "long-poll should wake immediately upon mutation")

    def test_activity_only_change_returns_lightweight_payload(self):
        self.server.runtime.poll(
            "deepseek",
            {"app": "dsh", "sessions": [{"id": "s-live", "status": "running", "workspace": str(self.ws)}]},
        )
        self.server.runtime.bind(self.pid, "deepseek", "s-live")

        _, initial = self._get("/api/state")
        seq0 = initial["revision"]
        rt0 = initial["runtime_hash"]
        act0 = initial["activity_hash"]

        # Record a native activity tick without mutating domain events or runtime bindings.
        self.server.runtime.observe(
            "deepseek",
            {"session": "s-live", "seq": 1, "event": {"type": "tool/call", "data": {"name": "pytest"}}},
        )
        st, body = self._get(f"/api/events?after={seq0}&runtime={rt0}&activity={act0}&wait=0")
        self.assertEqual(st, 200)
        self.assertTrue(body["changed"])
        self.assertEqual(body["scopes"], ["activity", "exec"])
        self.assertNotIn("state", body)
        self.assertIn("activity", body)
        self.assertEqual(body["activity"][0]["type"], "tool/call")


if __name__ == "__main__":
    unittest.main()
