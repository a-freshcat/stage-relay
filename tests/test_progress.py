"""Tests for Step 2: real progress reporting (`relay_progress`), substeps, stall threshold, and rules/v8."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from relay import brief, mcp, rules
from relay.domain import Invalid, Store
from relay.runtime import Runtime


class ProgressWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.ws = self.root / "ws"
        self.ws.mkdir()
        self.store = Store(self.root / "workspace.sqlite3")
        self.project = self.store.apply(
            "project_create",
            {
                "title": "进度测试项目",
                "goal": "验证 relay_progress 与子步骤进度。",
                "workspace": str(self.ws),
                "assignments": {"planner": "codex", "executor": "deepseek", "reporter": "codex"},
            },
        )
        self.pid = self.project["id"]

    def tearDown(self):
        self.tmp.cleanup()

    def _task(self, tid):
        p = next(x for x in self.store.snapshot()["projects"] if x["id"] == self.pid)
        return next(t for t in p["tasks"] if t["id"] == tid)

    def test_task_create_edit_with_substeps_and_progress_lifecycle(self):
        task = self.store.apply(
            "task_create",
            {
                "project_id": self.pid,
                "title": "实现进度条",
                "owner": "deepseek",
                "acceptance": "带单测",
                "steps": ["实现后端", "补充单测", "核对界面"],
            },
        )
        self.assertEqual([s["label"] for s in task["steps"]], ["实现后端", "补充单测", "核对界面"])
        self.assertTrue(all(s["done"] is False for s in task["steps"]))

        edited = self.store.apply(
            "task_edit",
            {
                "project_id": self.pid,
                "task_id": task["id"],
                "title": "实现进度条 v2",
                "owner": "deepseek",
                "acceptance": "带单测与边界",
                "steps": ["实现后端", "补充单测"],
            },
        )
        self.assertEqual(len(edited["steps"]), 2)

        # Undispatched task cannot report progress.
        with self.assertRaises(Invalid):
            self.store.apply("progress", {"project_id": self.pid, "task_id": task["id"], "phase": "started"}, "deepseek")

        self.store.apply("dispatch", {"project_id": self.pid})
        self.assertEqual(self._task(task["id"])["status"], "queued")

        # Non-owner cannot report progress.
        with self.assertRaises(Invalid):
            self.store.apply("progress", {"project_id": self.pid, "task_id": task["id"], "phase": "started"}, "codex")

        # Owner starts work -> queued promotes to running automatically.
        res1 = self.store.apply(
            "progress",
            {"project_id": self.pid, "task_id": task["id"], "phase": "started", "step": "实现后端", "note": "开始编码"},
            "deepseek",
        )
        self.assertEqual(res1["status"], "running")
        self.assertEqual(res1["progress"]["phase"], "started")
        self.assertEqual(self._task(task["id"])["status"], "running")

        # Complete first step via step_done=True.
        res2 = self.store.apply(
            "progress",
            {"project_id": self.pid, "task_id": task["id"], "step": "实现后端", "step_done": True, "note": "接口完成"},
            "deepseek",
        )
        self.assertEqual(res2["steps"], [{"label": "实现后端", "done": True}, {"label": "补充单测", "done": False}])

        # Executor adds a third step without losing existing done state, and marks second done.
        res3 = self.store.apply(
            "progress",
            {
                "project_id": self.pid,
                "task_id": task["id"],
                "steps": ["实现后端", "补充单测", "核对日志"],
                "done_steps": ["补充单测"],
                "phase": "done",
                "note": "准备提交 review",
            },
            "deepseek",
        )
        self.assertEqual(
            res3["steps"],
            [
                {"label": "实现后端", "done": True},
                {"label": "补充单测", "done": True},
                {"label": "核对日志", "done": False},
            ],
        )
        # phase="done" never auto-accepts the task.
        self.assertEqual(self._task(task["id"])["status"], "running")

        # History is capped at 10 entries.
        for i in range(12):
            self.store.apply(
                "progress",
                {"project_id": self.pid, "task_id": task["id"], "note": f"tick {i}"},
                "deepseek",
            )
        self.assertEqual(len(self._task(task["id"])["progress"]["history"]), 10)

    def test_progress_does_not_wake_other_members_and_respects_guards(self):
        task = self.store.apply(
            "task_create",
            {"project_id": self.pid, "title": "静默进度测试", "owner": "deepseek", "acceptance": "ok"},
        )
        self.store.apply("dispatch", {"project_id": self.pid})
        rt = Runtime(self.store)
        codex_payload = {"app": "codex", "sessions": [{"id": "sess-codex", "status": "idle", "workspace": str(self.ws)}]}
        dsh_payload = {"app": "dsh", "sessions": [{"id": "sess-dsh", "status": "idle", "workspace": str(self.ws)}]}
        rt.poll("codex", codex_payload)
        rt.poll("deepseek", dsh_payload)
        rt.bind(self.pid, "codex", "sess-codex")
        rt.bind(self.pid, "deepseek", "sess-dsh")
        # Drain initial dispatch jobs so only progress events remain.
        for agent, payload in [("codex", codex_payload), ("deepseek", dsh_payload)]:
            for job in rt.poll(agent, payload)["jobs"]:
                rt.receipt(agent, {"id": job["id"], "status": "delivered"})

        self.store.apply(
            "progress",
            {"project_id": self.pid, "task_id": task["id"], "phase": "started", "note": "开工"},
            "deepseek",
        )
        self.assertEqual(rt.poll("codex", codex_payload)["jobs"], [], "relay_progress must not wake planner")
        self.assertEqual(rt.poll("deepseek", dsh_payload)["jobs"], [], "relay_progress must not wake self")

        # Pause blocks progress.
        self.store.apply("pause", {"project_id": self.pid, "paused": True})
        with self.assertRaises(Invalid):
            self.store.apply("progress", {"project_id": self.pid, "task_id": task["id"], "note": "继续"}, "deepseek")
        self.store.apply("pause", {"project_id": self.pid, "paused": False})

        # Open issue blocking task rejects non-blocked progress but accepts phase="blocked".
        issue = self.store.apply(
            "issue_create",
            {"project_id": self.pid, "title": "阻塞议题", "body": "缺配置", "task_ids": [task["id"]]},
            "deepseek",
        )
        self.assertEqual(self._task(task["id"])["status"], "blocked")
        with self.assertRaises(Invalid):
            self.store.apply("progress", {"project_id": self.pid, "task_id": task["id"], "phase": "step", "note": "硬推"}, "deepseek")
        blocked_res = self.store.apply(
            "progress",
            {"project_id": self.pid, "task_id": task["id"], "phase": "blocked", "note": "等待议题结论"},
            "deepseek",
        )
        self.assertEqual(blocked_res["status"], "blocked")
        self.store.apply("resolve", {"project_id": self.pid, "issue_id": issue["id"]})

        # Submitted for review rejects progress until sent back for rework.
        self.store.apply(
            "report",
            {"project_id": self.pid, "task_id": task["id"], "status": "review", "evidence": "测试通过"},
            "deepseek",
        )
        with self.assertRaises(Invalid):
            self.store.apply("progress", {"project_id": self.pid, "task_id": task["id"], "note": "再改"}, "deepseek")

    def test_stall_threshold_user_only_and_validation(self):
        res = self.store.apply("stall_threshold_set", {"project_id": self.pid, "minutes": 25})
        self.assertEqual(res["stall_minutes"], 25)
        p = next(x for x in self.store.snapshot()["projects"] if x["id"] == self.pid)
        self.assertEqual(p["stall_minutes"], 25)

        # 0 disables stall alerts.
        self.store.apply("stall_threshold_set", {"project_id": self.pid, "minutes": 0})
        p = next(x for x in self.store.snapshot()["projects"] if x["id"] == self.pid)
        self.assertEqual(p["stall_minutes"], 0)

        with self.assertRaises(Invalid):
            self.store.apply("stall_threshold_set", {"project_id": self.pid, "minutes": -1})
        with self.assertRaises(Invalid):
            self.store.apply("stall_threshold_set", {"project_id": self.pid, "minutes": 300})
        with self.assertRaises(Invalid):
            self.store.apply("stall_threshold_set", {"project_id": self.pid, "minutes": 10}, "deepseek")

    def test_mcp_schema_brief_and_rules_v8(self):
        tool = next((t for t in mcp.TOOLS if t["name"] == "relay_progress"), None)
        self.assertIsNotNone(tool)
        self.assertEqual(mcp.ACTIONS["relay_progress"], "progress")
        self.assertFalse(tool["annotations"]["readOnlyHint"])

        self.assertGreaterEqual(int(rules.VERSION.rsplit("/v", 1)[1]), 8)
        self.assertIn("relay_progress", rules.digest("deepseek"))
        self.assertIn("relay_progress", rules.full("deepseek"))

        # Brief omits steps/progress keys when absent (zero overhead for existing tasks).
        plain = {"id": "t1", "title": "普通板块", "owner": "deepseek", "status": "queued", "acceptance": "a", "dispatched": True}
        plain_view = brief.task_view(plain)
        self.assertNotIn("steps", plain_view)
        self.assertNotIn("progress", plain_view)

        # Brief includes compact steps and progress (without history) when present.
        rich = {
            **plain,
            "steps": [{"label": "步骤1", "done": True}],
            "progress": {"phase": "step", "step": "步骤1", "note": "完成", "updated": "2026-11-09T10:00:00+00:00", "history": [{"note": "old"}]},
        }
        rich_view = brief.task_view(rich)
        self.assertEqual(rich_view["steps"], [{"label": "步骤1", "done": True}])
        self.assertNotIn("history", rich_view["progress"])
        self.assertEqual(rich_view["progress"]["step"], "步骤1")


if __name__ == "__main__":
    unittest.main()
