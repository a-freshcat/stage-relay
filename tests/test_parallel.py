import json
import stat
import time
import unittest
from pathlib import Path
from tempfile import mkdtemp
from unittest.mock import patch

from qa.qa_temp import QA_ROOT, remove_panel_scratch
from relay import parallel
from relay.domain import Invalid, Store
from relay.runtime import Runtime


class ParallelExecution(unittest.TestCase):
    @staticmethod
    def remove_fixture(folder):
        if folder.parent != QA_ROOT or folder.resolve() != folder:
            raise RuntimeError("Unexpected QA fixture path")
        for path in folder.rglob("*"):
            if path.is_file() and not path.is_symlink():
                path.chmod(stat.S_IREAD | stat.S_IWRITE)
        remove_panel_scratch(folder)

    def scenario(self, agent):
        folder = Path(mkdtemp(prefix="test-parallel-", dir=QA_ROOT))
        self.addCleanup(self.remove_fixture, folder)
        repo = folder / "repo"
        repo.mkdir()
        parallel.git(repo, "init", "-b", "main")
        parallel.git(repo, "config", "user.name", "Test")
        parallel.git(repo, "config", "user.email", "test@example.invalid")
        (repo / "README.md").write_text("base\n", encoding="utf8")
        parallel.git(repo, "add", "README.md")
        parallel.git(repo, "commit", "-m", "base")
        store = Store(folder / "state" / "workspace.sqlite3")
        runtime = Runtime(store)
        self.runtime = runtime
        self.repo = repo
        self.store = store
        self.agent = agent
        self.app = "dsh" if agent == "deepseek" else "codex"
        self.sessions = {}
        self.seqs = {}
        self.planner = "codex" if agent == "deepseek" else "deepseek"
        p = store.apply("project_create", {"title":"Parallel", "goal":"Run boards", "workspace":str(repo),
                        "assignments":{"planner":self.planner,"executor":agent,"reporter":self.planner}})
        self.pid = p["id"]
        self.advertise("main", str(repo))
        self.poll()
        runtime.bind(self.pid, agent, "main")
        self.act("parallel_configure", enabled=True, limit=2)
        self.tasks = [self.act("task_create", title=f"Work {i}", acceptance="Check result", owner=agent)
                      for i in range(3)]

    def act(self, action, **extra):
        return self.store.apply(action, {"project_id":self.pid, **extra})

    def advertise(self, session, workspace, status="idle"):
        self.sessions[session] = {"id":session,"workspace":workspace,"status":status,
                                  "provider":"native","model":"route"}

    def poll(self, advance=4):
        # Skip the separate route admission grace period between completed turns.
        with patch("relay.runtime.time.time", return_value=time.time() + advance):
            return self.runtime.poll(self.agent, {"app":self.app,"parallel_workers":True,
                                    "project_model_selection":True, "bound_session_resume":True,
                                    "sessions":list(self.sessions.values())})

    def receipt(self, job):
        self.runtime.check_parallel(self.agent, job["id"])
        self.runtime.receipt(self.agent, {"id":job["id"],"status":"delivered"})

    def turn(self, session, value, begin=True):
        events = [("turn/start",{"turnId":session})] if begin else []
        events += [("assistant/message",{"text":"STAGE_RELAY_RESULT " + json.dumps(value)}),
                   ("turn/end",{"turnId":session,"reason":{"kind":"completed"}})]
        for kind, data in events:
            seq = self.seqs.get(session, 0) + 1
            self.runtime.observe(self.agent, {"session":session,"seq":seq,"event":{"type":kind,"data":data}})
            self.seqs[session] = seq

    def create(self, job, session):
        self.runtime.check_parallel(self.agent, job["id"])
        self.runtime.created(self.agent, {"id":job["id"], "session":session})
        self.advertise(session, job["workspace"])

    def run_suite(self, agent):
        self.scenario(agent)
        ids = [t["id"] for t in self.tasks]
        self.act("dispatch", task_ids=ids)
        plan, = self.poll()["jobs"]
        self.assertEqual(plan["kind"], "parallel-coordinate")
        self.receipt(plan)
        self.turn("main", {"start":ids + ["unapproved"],"summary":"Run independent tasks"})
        first, = self.poll()["jobs"]
        self.assertEqual(first["kind"], "create-session")
        second, = self.poll()["jobs"]
        self.assertNotEqual(first["parallel_task"], second["parallel_task"])
        self.create(first, "worker-1")
        self.create(second, "worker-2")
        jobs = self.poll()["jobs"]
        self.assertEqual([j["kind"] for j in jobs], ["parallel-work", "parallel-work"])
        for job in jobs:
            self.receipt(job)
            self.sessions[job["session"]]["status"] = "running"
        self.assertEqual(self.poll()["jobs"], [])
        self.act("pause", paused=True)
        self.assertEqual(set(self.poll()["paused_sessions"]), {"main","worker-1","worker-2"})
        self.act("pause", paused=False)
        work = Path(first["workspace"])
        (work / "component.txt").write_text("new feature\n", encoding="utf8")
        parallel.git(work, "add", "component.txt")
        parallel.git(work, "commit", "-m", "feature")
        self.turn("worker-1", {"status":"review","evidence":"Verified fixture"})
        self.sessions["worker-1"]["status"] = "idle"
        jobs = self.poll()["jobs"]
        third, = [j for j in jobs if j["kind"] == "create-session"]
        self.assertEqual(third["parallel_task"], ids[2])
        base = parallel.git(self.repo, "rev-parse", "HEAD")
        self.assertFalse((self.repo / "component.txt").exists())
        self.act("accept", task_id=ids[0], approved=True, evidence="Verified")
        self.runtime = Runtime(self.store)
        linked = self.runtime.snapshot()["parallel_tasks"]
        self.assertEqual(linked[0]["session"], "worker-1")
        candidate = parallel.control(self.store, "prepare", {"project_id":self.pid,"task_ids":[ids[0]]})
        self.assertEqual(candidate["status"], "ready", candidate.get("detail"))
        self.assertEqual(parallel.git(self.repo, "rev-parse", "HEAD"), base)
        with self.assertRaises(Invalid):
            parallel.control(self.store, "apply", {"project_id":self.pid,"candidate_id":candidate["id"]})
        (self.repo / "local.txt").write_text("keep me", encoding="utf8")
        with self.assertRaises(Invalid):
            parallel.control(self.store, "apply", {"project_id":self.pid,"candidate_id":candidate["id"],"confirm":True})
        self.assertTrue((self.repo / "local.txt").is_file())
        (self.repo / "local.txt").unlink()
        parallel.git(self.repo, "commit", "--allow-empty", "-m", "advance project branch")
        with self.assertRaises(Invalid):
            parallel.control(self.store, "apply", {"project_id":self.pid,"candidate_id":candidate["id"],"confirm":True})
        candidate = parallel.control(self.store, "prepare", {"project_id":self.pid,"task_ids":[ids[0]]})
        result = parallel.control(self.store, "apply", {"project_id":self.pid,"candidate_id":candidate["id"],"confirm":True})
        self.assertEqual(result["status"], "applied")
        self.assertTrue((self.repo / "component.txt").is_file())

    def test_dsh_boards(self):
        self.run_suite("deepseek")

    def test_codex_boards(self):
        self.run_suite("codex")

    def test_refuses_ordinary_member_report_for_managed_board(self):
        self.scenario("deepseek")
        task_id = self.tasks[0]["id"]
        self.act("dispatch", task_ids=[task_id])
        with self.assertRaises(Invalid):
            self.store.apply("report", {"project_id":self.pid,"task_id":task_id,
                            "status":"review","evidence":"outside worker"}, "deepseek")
        job, = self.poll()["jobs"]
        self.act("pause", paused=True)
        with self.assertRaises(Invalid):
            self.runtime.check_parallel(self.agent, job["id"])

    def test_review_restarts_original_work_session_after_panel_restart(self):
        self.scenario("deepseek")
        task_id = self.tasks[0]["id"]
        self.act("dispatch", task_ids=[task_id])
        plan, = self.poll()["jobs"]
        self.receipt(plan)
        self.turn("main", {"start":[task_id],"summary":"Start"})
        create, = self.poll()["jobs"]
        self.create(create, "worker-1")
        self.assertTrue(self.runtime.created(self.agent, {"id":create["id"],"session":"worker-1"})["bound"])
        work, = self.poll()["jobs"]
        self.receipt(work)
        path = Path(create["workspace"])
        (path / "README.md").write_text("first version\n",encoding="utf8")
        parallel.git(path,"commit","-am","first version")
        self.turn("worker-1", {"status":"review","evidence":"First attempt"})
        self.act("accept", task_id=task_id, approved=False, evidence="Fix the output")
        self.runtime = Runtime(self.store)
        plan, = self.poll()["jobs"]
        self.receipt(plan)
        self.turn("main", {"start":[task_id],"summary":"Revision"})
        gone = self.sessions.pop("worker-1")
        result = self.poll()
        self.assertEqual(result["jobs"], [])
        self.assertEqual(result["resume_sessions"], [{"session":"worker-1","workspace":create["workspace"]}])
        self.sessions["worker-1"] = gone
        retry, = self.poll()["jobs"]
        self.assertEqual(retry["session"], "worker-1")
        self.assertIn("Fix the output", retry["prompt"])
        self.assertEqual(retry["workspace"], create["workspace"])

    def test_conflicting_board_candidates_do_not_modify_project_branch(self):
        self.scenario("deepseek")
        ids = [t["id"] for t in self.tasks[:2]]
        self.act("dispatch", task_ids=ids)
        plan, = self.poll()["jobs"]
        self.receipt(plan)
        self.turn("main", {"start":ids})
        creates = [self.poll()["jobs"][0], self.poll()["jobs"][0]]
        for i, create in enumerate(creates):
            self.create(create, f"worker-{i}")
        for i, job in enumerate(self.poll()["jobs"]):
            self.receipt(job)
            workspace = Path(job["workspace"])
            (workspace / "README.md").write_text(f"incompatible change {i}\n", encoding="utf8")
            parallel.git(workspace, "commit", "-am", f"change {i}")
            self.turn(job["session"], {"status":"review","evidence":"Checked"})
            self.act("accept", task_id=job["task_id"], approved=True, evidence="Checked")
        original = parallel.git(self.repo,"rev-parse","HEAD")
        candidate = parallel.control(self.store, "prepare", {"project_id":self.pid,"task_ids":ids})
        self.assertEqual(candidate["status"],"blocked")
        self.assertEqual(parallel.git(self.repo,"rev-parse","HEAD"),original)
        self.assertTrue(all(w["commit"] for w in self.runtime.snapshot()["parallel_tasks"]))

    def test_definite_rate_limit_delays_retry_on_same_session(self):
        self.scenario("deepseek")
        task_id = self.tasks[0]["id"]
        self.act("dispatch", task_ids=[task_id])
        plan, = self.poll()["jobs"]
        self.receipt(plan)
        self.turn("main", {"start":[task_id]})
        create, = self.poll()["jobs"]
        self.create(create, "worker-1")
        job, = self.poll()["jobs"]
        self.runtime.receipt(self.agent, {"id":job["id"],"status":"failed","detail":"HTTP 429 rate limit"})
        self.assertEqual(self.runtime.snapshot()["parallel_tasks"][0]["status"], "rate_limited")
        self.assertEqual(self.poll()["jobs"], [])
        retry, = self.poll(advance=65)["jobs"]
        self.assertEqual(retry["kind"], "parallel-work")
        self.assertEqual(retry["session"], "worker-1")
        self.assertNotEqual(retry["id"], job["id"])
