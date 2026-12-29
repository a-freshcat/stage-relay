import tempfile
import unittest
from pathlib import Path

from relay.domain import Invalid, Store
from relay.runtime import Runtime


class DiscussionWorkflow(unittest.TestCase):
    def setUp(self):
        scratch = self.enterContext(tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[1] / "qa"))
        self.root = Path(scratch)
        self.store = Store(self.root / "data" / "workspace.sqlite3")
        self.runtime = Runtime(self.store)
        self.roles = {"planner": "codex", "executor": "deepseek", "reporter": "codex"}

    def begin(self):
        return self.store.apply("discussion_create", {
            "goal": "参考已有的布局讨论首版方案。",
            "members": ["codex", "deepseek"],
            "models": {"deepseek": {"provider": "example", "model": "native-model"}},
        })

    def bind_dsh(self, project, session):
        self.runtime.poll("deepseek", self.host(project, session))
        self.runtime.bind(project["id"], "deepseek", session)

    @staticmethod
    def host(project, session, supports_model=True):
        return {"app": "dsh", "project_model_selection": supports_model, "sessions": [
            {"id": session, "status": "idle", "workspace": project["workspace"]}
        ]}

    def confirm(self, project):
        return self.store.apply("discussion_confirm", {
            "project_id": project["id"], "title": "正式项目",
            "goal": "完成已确认的方案", "task_title": "实现首版",
            "workspace": str(self.root), "assignments": self.roles, "models": project["models"],
        })

    def test_discussion_keeps_chat_and_starts_on_the_confirmed_workspace(self):
        draft = self.begin()
        pid = draft["id"]
        self.assertFalse(draft["assignments"])
        with self.assertRaises(Invalid):
            self.store.read_project("antigravity", pid)
        with self.assertRaisesRegex(Invalid, "请先确认"):
            self.store.apply("dispatch", {"project_id": pid})
        reply = self.store.apply("project_message", {"project_id": pid, "body": "先完成界面布局。"}, "codex")
        self.bind_dsh(draft, "draft-session")
        # An older plugin must not execute using its own default model.
        self.assertFalse(self.runtime.poll("deepseek", self.host(draft, "draft-session", False))["jobs"])

        project = self.confirm(draft)
        self.assertEqual(project["id"], pid)
        self.assertFalse(project["discussion"])
        self.assertEqual([m["id"] for m in project["chat"]], [draft["chat"][0]["id"], reply["id"]])
        self.assertEqual(project["tasks"][0]["status"], "queued")
        self.assertFalse(self.runtime.poll("deepseek", self.host(draft, "draft-session"))["jobs"])
        self.bind_dsh(project, "project-session")
        jobs = self.runtime.poll("deepseek", self.host(project, "project-session"))["jobs"]
        self.assertEqual([job["kind"] for job in jobs], ["task_queued"])
        self.assertEqual(jobs[0]["model_selection"], draft["models"]["deepseek"])
        self.assertIn("完成已确认的方案", jobs[0]["prompt"])
        with self.assertRaisesRegex(Invalid, "已转为正式项目"):
            self.confirm(draft)

    def test_draft_wakes_native_agent_and_refuses_confirmation_while_leased(self):
        draft = self.begin()
        self.bind_dsh(draft, "discussion-session")
        jobs = self.runtime.poll("deepseek", self.host(draft, "discussion-session"))["jobs"]
        self.assertEqual([job["kind"] for job in jobs], ["project_message"])
        self.assertIn("等用户正式确认项目后再实施", jobs[0]["prompt"])
        with self.assertRaisesRegex(Invalid, "原生执行在途"):
            self.confirm(draft)

    def test_dsh_plugin_reload_releases_existing_queue_without_resending(self):
        draft = self.begin()
        session = "discussion-session"
        self.bind_dsh(draft, session)
        old_host = self.host(draft, session, False)
        self.assertEqual(self.runtime.poll("deepseek", old_host)["jobs"], [])
        self.store.apply("project_message", {"project_id": draft["id"], "body": "请补充方案",
                                             "mentions": ["deepseek"]})
        self.assertEqual(self.runtime.poll("deepseek", old_host)["jobs"], [])

        modern_host = self.host(draft, session)
        jobs = self.runtime.poll("deepseek", modern_host)["jobs"]
        self.assertEqual(len(jobs), 1)
        self.assertEqual(len(jobs[0]["merged_events"]), 1)
        self.assertEqual(jobs[0]["model_selection"], draft["models"]["deepseek"])
        self.assertEqual(self.runtime.poll("deepseek", modern_host)["jobs"], [])

    def test_dsh_requests_restore_before_leasing_an_unloaded_discussion(self):
        draft = self.begin()
        session = "persisted-discussion"
        self.bind_dsh(draft, session)
        unloaded = {**self.host(draft, session), "bound_session_resume": True, "sessions": []}
        pending = self.runtime.poll("deepseek", unloaded)
        self.assertEqual(pending["jobs"], [])
        self.assertEqual(pending["resume_sessions"], [{"session": session, "workspace": draft["workspace"]}])
        self.store.apply("pause", {"project_id": draft["id"], "paused": True})
        self.assertEqual(self.runtime.poll("deepseek", unloaded)["resume_sessions"], [])
        self.store.apply("pause", {"project_id": draft["id"], "paused": False})
        restored = self.runtime.poll("deepseek", {**self.host(draft, session), "bound_session_resume": True})
        self.assertEqual(restored["resume_sessions"], [])
        self.assertEqual([job["session"] for job in restored["jobs"]], [session])
        self.assertEqual(self.runtime.poll("deepseek", self.host(draft, session))["jobs"], [])

    def test_catalog_is_available_before_any_project_binding(self):
        self.runtime.poll("codex", {"app": "codex", "sessions": []})
        command = self.runtime.model_command(None, "codex", "model-catalog")
        jobs = self.runtime.poll("codex", {"app": "codex", "sessions": []})["jobs"]
        self.assertEqual([(job["id"], job["kind"]) for job in jobs], [(command["id"], "model-catalog")])
        self.runtime.receipt("codex", {"id": command["id"], "status": "delivered",
                                       "result": {"models": [{"model": "test"}]}})
        self.assertEqual(self.runtime.snapshot()["jobs"][0]["detail"]["result"]["models"], [{"model": "test"}])

    def test_discussion_binds_existing_antigravity_chat_in_its_workspace(self):
        session = {"id": "existing-cascade", "workspace": str(self.root), "status": "idle"}
        host = {"app": "antigravity", "sessions": [session]}
        self.runtime.poll("antigravity", host)
        args = {"goal": "先讨论参考案例", "members": ["antigravity", "codex"],
                "antigravity_session": session["id"]}
        draft = self.store.apply("discussion_create", args)
        self.assertEqual(draft["workspace"], str(self.root.resolve()))
        self.assertEqual(self.runtime.snapshot()["bindings"][0]["session"], session["id"])
        jobs = self.runtime.poll("antigravity", host)["jobs"]
        self.assertEqual([(j["project"], j["session"], j["kind"]) for j in jobs],
                         [(draft["id"], session["id"], "project_message")])
        with self.assertRaisesRegex(Invalid, "已绑定其他项目"):
            self.store.apply("discussion_create", args)
        self.assertEqual(len([p for p in self.store.snapshot()["projects"] if p.get("discussion")]), 1)

    def test_existing_discussion_can_bind_antigravity_in_its_confirmed_workspace(self):
        draft = self.store.apply("discussion_create", {"goal": "讨论设计", "members": ["codex", "antigravity"]})
        pid = draft["id"]
        workspace = self.root / "existing-workspace"
        workspace.mkdir()
        session = {"id": "antigravity-chat", "workspace": str(workspace), "status": "idle"}
        host = {"app": "antigravity", "sessions": [session]}
        runtime = self.runtime
        runtime.poll("antigravity", host)
        with self.assertRaises(Invalid):
            runtime.bind(pid, "antigravity", session["id"])
        runtime.bind(pid, "antigravity", session["id"], discussion_workspace=str(workspace))
        self.assertEqual(self.store.read_project("antigravity", pid)["workspace"], draft["workspace"])
        offline = {**host, "sessions": []}
        self.assertEqual(runtime.poll("antigravity", offline)["jobs"], [])
        # A restarted panel uses the persisted binding and rejects a host
        # advertising the same session ID with a different work directory.
        runtime = Runtime(self.store)
        changed = {**host, "sessions": [{**session, "workspace": draft["workspace"]}]}
        self.assertEqual(runtime.poll("antigravity", changed)["jobs"], [])
        jobs = runtime.poll("antigravity", host)["jobs"]
        self.assertEqual(len(jobs), 1)
        self.assertEqual(jobs[0]["brief"]["project"]["workspace"], str(workspace.resolve()))

    def test_discussion_workspace_override_ends_at_project_confirmation(self):
        draft = self.store.apply("discussion_create", {"goal": "讨论", "members": ["antigravity", "codex"]})
        session = {"id": "other-workspace", "workspace": str(self.root), "status": "idle"}
        self.runtime.poll("antigravity", {"app": "antigravity", "sessions": [session]})
        self.runtime.bind(draft["id"], "antigravity", session["id"], discussion_workspace=str(self.root))
        result = self.store.apply("discussion_confirm", {
            "project_id": draft["id"], "title": "正式项目", "goal": "实行方案", "task_title": "交付",
            "workspace": draft["workspace"], "assignments": self.roles,
        })
        self.assertEqual(result["chat"], draft["chat"])
        self.assertNotIn("discussion_workspaces", result)
        self.assertFalse(self.runtime.snapshot()["bindings"])
