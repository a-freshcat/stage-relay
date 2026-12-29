"""Tests for Step 4: pinned agenda, sequential roundtable waking, stance/reply_to,
unmentioned routing to moderator, and moderator convergence into user decisions.
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from relay import brief, mcp, rules
from relay.domain import Invalid, Store
from relay.runtime import Runtime


class DiscussionOrderTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.ws = self.root / "ws"
        self.ws.mkdir()
        self.store = Store(self.root / "workspace.sqlite3")
        self.runtime = Runtime(self.store)
        self.project = self.store.apply(
            "project_create",
            {
                "title": "圆桌讨论测试",
                "goal": "验证置顶议程、圆桌轮流与主持人收敛。",
                "workspace": str(self.ws),
                "assignments": {"planner": "codex", "executor": "deepseek", "reporter": "antigravity"},
                "order": {"mode": "roundtable", "moderator": "planner", "max_rounds": 2},
            },
        )
        self.pid = self.project["id"]
        self.hosts = {}
        for agent, app in [("codex", "codex"), ("deepseek", "dsh"), ("antigravity", "antigravity")]:
            sid = f"sess-{agent}"
            payload = {"app": app, "project_model_selection": True,
                       "sessions": [{"id": sid, "status": "idle", "workspace": str(self.ws)}]}
            self.hosts[agent] = (sid, payload)
            self.runtime.poll(agent, payload)
            self.runtime.bind(self.pid, agent, sid)
        # Drain initial project creation events.
        for agent in self.hosts:
            self._drain(agent)

    def tearDown(self):
        self.tmp.cleanup()

    def _drain(self, agent):
        _, payload = self.hosts[agent]
        jobs = self.runtime.poll(agent, payload)["jobs"]
        for job in jobs:
            self.runtime.receipt(agent, {"id": job["id"], "status": "delivered"})
        return jobs

    def _project(self):
        return next(p for p in self.store.snapshot()["projects"] if p["id"] == self.pid)

    def test_sequential_roundtable_wakes_in_order_and_hands_to_moderator_converge(self):
        issue = self.store.apply(
            "issue_create",
            {
                "project_id": self.pid,
                "title": "缓存失效方案讨论",
                "body": "@deepseek @Antigravity 请依次评估缓存方案",
                "members": ["codex", "deepseek", "antigravity"],
                "agenda": {
                    "goal": "确定采用本地 TTL 还是事件主动失效",
                    "ask": ["deepseek", "antigravity"],
                    "done_when": "收敛出 A/B 选项交用户拍板",
                },
                "order": {"mode": "roundtable", "moderator": "planner", "max_rounds": 2},
            },
            "user",
        )
        iid = issue["id"]
        # Drain issue_create (only DSH should wake first — NOT Antigravity!).
        dsh_jobs = self._drain("deepseek")
        ag_jobs = self._drain("antigravity")
        codex_jobs = self._drain("codex")
        self.assertEqual(len(dsh_jobs), 1, "first speaker DSH must wake")
        self.assertEqual(ag_jobs, [], "second speaker Antigravity must NOT wake simultaneously")
        self.assertEqual(codex_jobs, [], "moderator Codex waits until round finishes")
        # Pinned agenda travels at top of wake context.
        self.assertEqual(dsh_jobs[0]["brief"]["context"]["agenda"]["goal"], "确定采用本地 TTL 还是事件主动失效")

        # 1) DSH replies with stance parsed from first line.
        m1 = self.store.apply(
            "message",
            {"project_id": self.pid, "issue_id": iid, "body": "【同意】事件主动失效更稳，实现约半天。"},
            "deepseek",
        )
        self.assertEqual(m1["stance"], "agree")

        # DSH cannot double-speak in the same round.
        with self.assertRaises(Invalid):
            self.store.apply(
                "message",
                {"project_id": self.pid, "issue_id": iid, "body": "我再补充一句"},
                "deepseek",
            )

        # Now Antigravity wakes and sees DSH's reply in focus_messages!
        ag_jobs2 = self._drain("antigravity")
        self.assertEqual(len(ag_jobs2), 1, "second speaker Antigravity must wake after DSH replies")
        focus_bodies = [m["body"] for m in ag_jobs2[0]["brief"]["context"]["issue"]["focus_messages"]]
        self.assertTrue(any("事件主动失效更稳" in b for b in focus_bodies), "speaker #2 must see speaker #1 reply")
        self.assertEqual(self._drain("codex"), [], "moderator still waits until Antigravity finishes")

        # 2) Antigravity replies quoting DSH with disagree stance.
        m2 = self.store.apply(
            "message",
            {
                "project_id": self.pid,
                "issue_id": iid,
                "body": "事件主动失效在断线重连后容易漏清，建议保底加短 TTL。",
                "stance": "disagree",
                "reply_to": m1["id"],
            },
            "antigravity",
        )
        self.assertEqual(m2["stance"], "disagree")
        self.assertEqual(m2["reply_to"], m1["id"])

        # Round complete -> moderator (Codex) automatically wakes with relay_converge instruction!
        codex_jobs2 = self._drain("codex")
        self.assertEqual(len(codex_jobs2), 1, "moderator must wake to converge after all speakers finish")
        self.assertEqual(codex_jobs2[0]["brief"]["reply"]["tool"], "relay_converge")
        self.assertEqual(codex_jobs2[0]["brief"]["roundtable"]["step"], "converge")

        # Non-moderator cannot converge.
        with self.assertRaises(Invalid):
            self.store.apply(
                "converge",
                {
                    "project_id": self.pid, "issue_id": iid, "summary": "越权小结",
                    "options": [{"title": "A", "detail": "a"}, {"title": "B", "detail": "b"}],
                },
                "deepseek",
            )

        # 3) Moderator Codex submits convergence summary + A/B options -> enters user decisions!
        conv = self.store.apply(
            "converge",
            {
                "project_id": self.pid,
                "issue_id": iid,
                "summary": "DSH 倾向事件主动失效；AG 指出重连漏清风险并建议叠加短 TTL。",
                "options": [
                    {"title": "纯事件主动失效", "detail": "结构简单，需在重连时全量刷新。"},
                    {"title": "事件失效 + 60s 兜底 TTL", "detail": "兼顾实时性与兜底一致性。"},
                ],
            },
            "codex",
        )
        self.assertEqual(len(conv["options"]), 2)
        updated_issue = next(i for i in self._project()["issues"] if i["id"] == iid)
        self.assertEqual(len(updated_issue["options"]), 2)
        self.assertIn("叠加短 TTL", updated_issue["convergence"]["summary"])
        self.assertFalse(updated_issue["order"]["awaiting_moderator"])
        # Converge waits for user decision and wakes zero agents.
        for agent in self.hosts:
            self.assertEqual(self._drain(agent), [])

    def test_unmentioned_message_in_roundtable_routes_to_moderator_only(self):
        # Project chat has roundtable mode with planner=codex as moderator.
        self.store.apply("project_message", {"project_id": self.pid, "body": "讨论一下下一步排期"}, "user")
        self.assertEqual(len(self._drain("codex")), 1, "moderator must receive unmentioned message")
        self.assertEqual(self._drain("deepseek"), [], "non-moderator DSH must not be woken on unmentioned message")
        self.assertEqual(self._drain("antigravity"), [], "non-moderator AG must not be woken on unmentioned message")

        # Moderator delegates to DSH -> DSH wakes cleanly.
        self.store.apply(
            "project_message",
            {"project_id": self.pid, "body": "@deepseek 【提问】后端接口这周能封版吗？"},
            "codex",
        )
        dsh_jobs = self._drain("deepseek")
        self.assertEqual(len(dsh_jobs), 1)
        self.assertEqual(self._drain("antigravity"), [])

    def test_agenda_edit_order_switch_reply_validation_and_rules_v9(self):
        # Set & clear project chat agenda.
        res = self.store.apply(
            "thread_agenda_set",
            {"project_id": self.pid, "agenda": {"goal": "统一错误处理", "ask": ["codex"], "done_when": "方案确认"}},
        )
        self.assertEqual(res["agenda"]["goal"], "统一错误处理")
        cleared = self.store.apply("thread_agenda_set", {"project_id": self.pid, "agenda": None})
        self.assertIsNone(cleared["agenda"])

        # Switch project chat to parallel mode and verify moderator=user option.
        switched = self.store.apply(
            "thread_order_set",
            {"project_id": self.pid, "order": {"mode": "parallel", "moderator": "user", "max_rounds": 4}},
        )
        self.assertEqual(switched["order"]["mode"], "parallel")
        self.assertEqual(switched["order"]["moderator"], "user")

        # Invalid reply_to rejected.
        with self.assertRaises(Invalid):
            self.store.apply("project_message", {"project_id": self.pid, "body": "测试", "reply_to": "no-such-msg"})

        # MCP tools & rules v9.
        tool = next((t for t in mcp.TOOLS if t["name"] == "relay_converge"), None)
        self.assertIsNotNone(tool)
        self.assertEqual(mcp.ACTIONS["relay_converge"], "converge")
        self.assertIn("request_id", tool["inputSchema"]["properties"])
        send_tool = next(t for t in mcp.TOOLS if t["name"] == "relay_send_message")
        self.assertIn("stance", send_tool["inputSchema"]["properties"])
        self.assertIn("reply_to", send_tool["inputSchema"]["properties"])
        self.assertEqual(rules.VERSION, "stage-relay/rules/v9")
        self.assertIn("relay_converge", rules.digest("codex"))
        self.assertIn("relay_converge", rules.full("codex"))

    def test_standby_member_spends_zero_wakes_and_honors_single_turn_user_override(self):
        # Put Antigravity on standby while keeping it in the 3-member project.
        res = self.store.apply("standby_set", {"project_id": self.pid, "agent_id": "antigravity", "standby": True})
        self.assertEqual(res["standby_members"], ["antigravity"])
        self.assertIn("antigravity", self._project()["assignments"].values())

        # Create a 3-member roundtable issue mentioning only DSH -> Antigravity sleeps with 0 wakes.
        issue = self.store.apply(
            "issue_create",
            {
                "project_id": self.pid,
                "title": "修一个接口空指针 BUG",
                "body": "@deepseek 看下报错日志",
                "members": ["codex", "deepseek", "antigravity"],
                "order": {"mode": "roundtable", "moderator": "planner", "max_rounds": 2},
            },
            "user",
        )
        iid = issue["id"]
        self.assertEqual(len(self._drain("deepseek")), 1)
        self.assertEqual(self._drain("antigravity"), [], "standby member must not wake on background issue")
        self.assertEqual(self._drain("codex"), [])

        # Another agent @mentioning the standby member must NOT wake it.
        self.store.apply(
            "message",
            {"project_id": self.pid, "issue_id": iid, "body": "@Antigravity 你怎么看？"},
            "deepseek",
        )
        self.assertEqual(self._drain("antigravity"), [], "non-user @mention must not wake standby member")
        # Moderator still gets roundtable converge wake because DSH finished its turn.
        self.assertEqual(len(self._drain("codex")), 1)

        # Project chat unmentioned message also leaves Antigravity silent.
        self.store.apply("project_message", {"project_id": self.pid, "body": "讨论一下发布节奏"}, "user")
        self.assertEqual(len(self._drain("codex")), 1)
        self.assertEqual(self._drain("antigravity"), [])

        # Explicit USER @Antigravity wakes it for THIS single turn while keeping it on standby!
        self.store.apply("project_message", {"project_id": self.pid, "body": "@Antigravity 帮我复核一下文案"}, "user")
        ag_override = self._drain("antigravity")
        self.assertEqual(len(ag_override), 1, "explicit user @ must wake standby member once")
        self.assertIn("antigravity", self._project()["standby_members"], "single-turn override must keep member on standby")

        # Subsequent project chat does NOT wake Antigravity again.
        self.store.apply("project_message", {"project_id": self.pid, "body": "继续看其他模块"}, "user")
        self._drain("codex")
        self.assertEqual(self._drain("antigravity"), [], "member must remain muted after single-turn override")

        # Verify zero deferred backlog rows were accumulated for standby Antigravity.
        with self.store.connect() as db:
            deferred_count = db.execute(
                "SELECT COUNT(*) FROM native_deferred WHERE project=? AND agent='antigravity'", (self.pid,)
            ).fetchone()[0]
        self.assertEqual(deferred_count, 0)

        # Restoring from standby must NOT replay skipped backlog, and resumes normal waking afterward.
        res2 = self.store.apply("standby_set", {"project_id": self.pid, "agent_id": "antigravity", "standby": False})
        self.assertEqual(res2["standby_members"], [])
        self.assertEqual(self._drain("antigravity"), [], "unmuting must not replay old skipped messages")

        self.store.apply("project_message", {"project_id": self.pid, "body": "@Antigravity 现在恢复参与"}, "codex")
        self.assertEqual(len(self._drain("antigravity")), 1, "unmuted member wakes normally again")

    def test_member_drafted_converge_review_edit_and_direct_run(self):
        # Put Antigravity on standby so we also verify converge_request overrides standby cleanly.
        self.store.apply("standby_set", {"project_id": self.pid, "agent_id": "antigravity", "standby": True})
        issue = self.store.apply(
            "issue_create",
            {
                "project_id": self.pid,
                "title": "重试退避策略选择",
                "body": "@deepseek 请评估指数退避与固定间隔",
                "members": ["codex", "deepseek", "antigravity"],
            },
            "user",
        )
        iid = issue["id"]
        self._drain("deepseek")
        self._drain("codex")
        self._drain("antigravity")

        # 1) User asks Antigravity specifically to draft the convergence summary.
        req = self.store.apply(
            "converge_request",
            {"project_id": self.pid, "issue_id": iid, "agent_id": "antigravity", "request_id": "convreq-1", "note": "重点对比雪崩风险"},
            "user",
        )
        self.assertEqual(req["status"], "requested")
        ag_jobs = self._drain("antigravity")
        self.assertEqual(len(ag_jobs), 1, "requested drafter must wake even if on standby")
        self.assertEqual(self._drain("codex"), [], "other members must not wake on converge_request")
        self.assertEqual(self._drain("deepseek"), [])
        self.assertEqual(ag_jobs[0]["brief"]["reply"]["tool"], "relay_converge")
        self.assertEqual(ag_jobs[0]["brief"]["reply"]["request_id"], "convreq-1")
        self.assertIn("重点对比雪崩风险", ag_jobs[0]["brief"]["reply"]["expectation"])

        # Another member cannot hijack someone else's draft request.
        with self.assertRaises(Invalid):
            self.store.apply(
                "converge",
                {
                    "project_id": self.pid, "issue_id": iid, "request_id": "convreq-1",
                    "summary": "冒名提交",
                    "options": [{"title": "A", "detail": "a"}, {"title": "B", "detail": "b"}],
                },
                "deepseek",
            )

        # 2) Requested drafter submits draft -> waits for user review, does not publish or wake anyone.
        draft = self.store.apply(
            "converge",
            {
                "project_id": self.pid,
                "issue_id": iid,
                "request_id": "convreq-1",
                "summary": "初稿：指数退避可减轻雪崩，固定间隔更易排查。",
                "options": [
                    {"title": "固定 2s 重试", "detail": "简单直观"},
                    {"title": "指数退避 + 抖动", "detail": "高并发更稳"},
                ],
            },
            "antigravity",
        )
        self.assertEqual(draft["status"], "ready")
        cur_issue = next(i for i in self._project()["issues"] if i["id"] == iid)
        self.assertEqual(cur_issue["options"], [], "draft must not publish final options before user review")
        self.assertEqual(cur_issue["converge_draft"]["status"], "ready")
        for agent in self.hosts:
            self.assertEqual(self._drain(agent), [])

        # 3) User edits the draft and directly adopts Option B + merges to chat & archives issue!
        applied = self.store.apply(
            "converge",
            {
                "project_id": self.pid,
                "issue_id": iid,
                "summary": "用户审改后：采用指数退避（上限 30s）并加随机抖动。",
                "options": [
                    {"title": "固定 2s 重试", "detail": "不采用"},
                    {"title": "指数退避（上限 30s）", "detail": "兼顾恢复速度与抗抖动"},
                ],
                "resolve_option_index": 1,
                "merge_to_chat": True,
                "archive_after": True,
            },
            "user",
        )
        self.assertTrue(applied["archived"])
        cur_issue = next(i for i in self._project()["issues"] if i["id"] == iid)
        self.assertEqual(cur_issue["status"], "resolved")
        self.assertTrue(cur_issue["archived"])
        self.assertTrue(cur_issue["merged_to_chat"])
        self.assertNotIn("converge_draft", cur_issue)
        self.assertTrue(any("【议题归档】" in m["body"] and "指数退避（上限 30s）" in m["body"] for m in self._project()["chat"]))
        # Active non-standby members wake to execute the adopted option; standby member stays asleep.
        self.assertEqual(len(self._drain("codex")), 1, "active planner must wake for adopted option")
        self.assertEqual(len(self._drain("deepseek")), 1, "active executor must wake for adopted option")
        self.assertEqual(self._drain("antigravity"), [], "standby member stays asleep during execution")

        # 4) Also verify project-chat converge_request -> failed draft -> new draft -> direct run.
        self.store.apply("thread_agenda_set", {"project_id": self.pid, "agenda": {"goal": "日志级别规范", "ask": ["deepseek"], "done_when": "确认默认级别"}})
        self.store.apply("converge_request", {"project_id": self.pid, "agent_id": "deepseek", "request_id": "convreq-p1"}, "user")
        dsh_p = self._drain("deepseek")
        self.assertEqual(len(dsh_p), 1)
        self.assertEqual(dsh_p[0]["brief"]["context"]["agenda"]["goal"], "日志级别规范")
        failed = self.store.apply(
            "converge",
            {"project_id": self.pid, "request_id": "convreq-p1", "status": "failed", "error": "需要先补齐日志样本"},
            "deepseek",
        )
        self.assertEqual(failed["status"], "failed")
        self.assertEqual(self._project()["chat_converge_draft"]["error"], "需要先补齐日志样本")

        # User directly submits & runs option A from project chat.
        run_p = self.store.apply(
            "converge",
            {
                "project_id": self.pid,
                "title": "默认日志级别",
                "summary": "生产默认 INFO，调试按需开 DEBUG。",
                "options": [
                    {"title": "默认 INFO", "detail": "控制磁盘体积"},
                    {"title": "默认 DEBUG", "detail": "信息全但占空间"},
                ],
                "resolve_option_index": 0,
            },
            "user",
        )
        self.assertTrue(run_p["archived"], "direct project-chat run archives synthetic wrapper issue")
        self.assertNotIn("chat_converge_draft", self._project())
        self.assertTrue(any("【讨论小结 · 已采纳】" in m["body"] for m in self._project()["chat"]))
        self.assertEqual(len(self._drain("codex")), 1, "project-chat direct run wakes active codex")
        self.assertEqual(len(self._drain("deepseek")), 1, "project-chat direct run wakes active deepseek")
        self.assertEqual(self._drain("antigravity"), [], "standby antigravity still silent")

    def test_bugfix_issue_auto_merge_archive_and_recovery(self):
        # 1) Plain bug-fix discussion issue (no options) resolved with merge + archive -> 0 wakes, merged note in chat.
        bug = self.store.apply(
            "issue_create",
            {
                "project_id": self.pid,
                "title": "修复刷新时偶发白屏 BUG",
                "body": "@deepseek 排查白屏原因",
                "members": ["codex", "deepseek"],
            },
            "user",
        )
        self._drain("deepseek")
        self._drain("codex")
        self.store.apply(
            "resolve",
            {
                "project_id": self.pid,
                "issue_id": bug["id"],
                "note": "已在 patchRegions 增加空节点兜底，回归通过",
                "merge_to_chat": True,
                "archive_after": True,
            },
            "user",
        )
        proj = self._project()
        archived_bug = next(i for i in proj["issues"] if i["id"] == bug["id"])
        self.assertEqual(archived_bug["status"], "resolved")
        self.assertTrue(archived_bug["archived"])
        self.assertTrue(archived_bug["merged_to_chat"])
        merged_msg = next((m for m in proj["chat"] if m.get("archived_issue_id") == bug["id"]), None)
        self.assertIsNotNone(merged_msg)
        self.assertIn("【议题归档】", merged_msg["body"])
        self.assertIn("空节点兜底", merged_msg["body"])
        # Resolving & archiving a finished bug-fix thread must NOT wake anyone.
        for agent in self.hosts:
            self.assertEqual(self._drain(agent), [])

        # Soft archive is 100% recoverable via record_restore.
        self.store.apply("record_restore", {"project_id": self.pid, "kind": "issue", "item_id": bug["id"]}, "user")
        restored = next(i for i in self._project()["issues"] if i["id"] == bug["id"])
        self.assertFalse(restored["archived"])

        # 2) Legacy resolved unarchived issue can be merged & archived in one click via issue_merge_archive.
        legacy = self.store.apply(
            "issue_create",
            {"project_id": self.pid, "title": "旧版样式错位 BUG", "body": "@deepseek 修复", "members": ["codex", "deepseek"]},
            "user",
        )
        self._drain("deepseek")
        with self.assertRaises(Invalid):
            self.store.apply("issue_merge_archive", {"project_id": self.pid, "issue_id": legacy["id"]}, "user")
        self.store.apply("resolve", {"project_id": self.pid, "issue_id": legacy["id"], "note": "已对齐"}, "user")
        self._drain("codex")
        self._drain("deepseek")
        merged = self.store.apply("issue_merge_archive", {"project_id": self.pid, "issue_id": legacy["id"]}, "user")
        self.assertTrue(merged["archived"])
        self.assertTrue(merged["merged_to_chat"])
        self.assertTrue(any(m.get("archived_issue_id") == legacy["id"] for m in self._project()["chat"]))
        for agent in self.hosts:
            self.assertEqual(self._drain(agent), [])

    def test_demo_project_converge_request_produces_simulated_draft_without_wakes(self):
        demo = self.store.apply("demo_create", {"title": "演示收敛"}, "user")
        draft = self.store.apply(
            "converge_request",
            {"project_id": demo["id"], "agent_id": "deepseek", "request_id": "convreq-demo", "note": "对比改动量"},
            "user",
        )
        self.assertEqual(draft["status"], "ready")
        self.assertTrue(draft.get("demo_simulated"))
        self.assertIn("对比改动量", draft["summary"])
        self.assertEqual(len(draft["options"]), 2)
        for agent in self.hosts:
            self.assertEqual(self._drain(agent), [])


if __name__ == "__main__":
    unittest.main()
