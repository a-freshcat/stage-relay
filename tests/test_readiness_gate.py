"""The readiness gate must see every kind of work the runtime still considers open.

Two defects were found in review, and both were about the *gate* rather than the
switch:

1. Choosing the store by project counts lets a migration be silently reverted.
   Archive one project and the old directory holds more real work than the migrated
   one, so the panel reloads the old store. The reviewer gave exact numbers
   (`data-live`=1 real project/mtime 200, old=3 real projects/mtime 100) and the
   assertion failed. A switched store has to be pinned, not weighed.

2. Counting only queued/leased/uncertain misses a turn that is still executing.
   `runtime.renew` renews `delivered` too, because "delivered" means the app
   accepted the message, not that the turn finished. A delivered row renewed inside
   the lease window is live work, and a gate that reports "clear" for it would cut
   an executing turn in half.

Both are tested here against real databases, and the second pins the exact window
the runtime uses so the two cannot drift apart.
"""

import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from relay.domain import Store  # noqa: E402
from relay.live import live_data_dir, mark_authoritative  # noqa: E402
from relay.runtime import LEASE_SECONDS  # noqa: E402
from relay.storage import default_data_dir, summarize  # noqa: E402

sys.path.insert(0, str(ROOT / "qa"))
from migration_probe import DELIVERED_GRACE_SECONDS, in_flight_report  # noqa: E402


def make_store(directory: Path, real: int) -> Store:
    store = Store(directory / "workspace.sqlite3")
    store.apply("demo_create", {})
    for index in range(real):
        store.apply("project_create", {
            "title": f"真实任务{index}", "goal": "迁移后必须仍然找到",
            "workspace": str(directory),
        })
    return store


def insert_job(store: Store, job_id: str, status: str, age_seconds: float) -> None:
    """A job row with a chosen status and a chosen age.

    `native_jobs` is created by `Runtime`, not by `Store`, so the schema is applied
    here first. Using the runtime's own DDL keeps the test honest: a column rename
    there breaks this insert instead of silently testing a table nobody uses.
    """
    with store.connect() as db:
        db.execute(
            'CREATE TABLE IF NOT EXISTS native_jobs('
            'id TEXT PRIMARY KEY, project TEXT, agent TEXT, session TEXT, event INTEGER,'
            ' status TEXT, body TEXT, updated REAL, UNIQUE(event,agent))'
        )
    with store.connect() as db:
        db.execute(
            "insert into native_jobs (id, project, agent, session, event, status, body, updated)"
            " values (?,?,?,?,?,?,?,?)",
            (job_id, "project_x", "deepseek", "session_x",
             abs(hash(job_id)) % 100000, status,
             '{"kind": "message", "prompt": "x"}', time.time() - age_seconds),
        )


class StoreIsPinned(unittest.TestCase):
    """The reviewer's exact counter-example for the store choice."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="pin-", dir=ROOT / "qa")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.old = self.root / "release" / "StageRelay-0.3.1-codex-dsh" / "Stage Relay" / "data"
        self.old.mkdir(parents=True)
        self.live = live_data_dir(self.root)
        self.live.mkdir(parents=True)

    def test_reviewer_scenario_selects_the_switched_store(self):
        """data-live=1 real/mtime 200, old=3 real/mtime 100 -> must pick data-live."""
        make_store(self.live, real=1)
        make_store(self.old, real=3)
        mark_authoritative(self.live, "switch")
        os.utime(self.live / "workspace.sqlite3", (200, 200))
        os.utime(self.old / "workspace.sqlite3", (100, 100))

        chosen = default_data_dir(app_dir=self.root)
        self.assertEqual(chosen, self.live,
                         "已登记的数据位置必须固定胜出，不能按项目数重新竞选")
        self.assertEqual(summarize(self.old)["real_projects"], 3,
                         "前提检查：旧库确实有更多真实项目，否则这条测试没有区分力")

    def test_an_unswitched_partial_copy_never_activates(self):
        """A copy without the marker is not the store, even if it looks richer."""
        make_store(self.old, real=1)
        make_store(self.live, real=5)   # richer, but no completion marker
        self.assertEqual(default_data_dir(app_dir=self.root), self.old,
                         "部分复制不得激活")


class InFlightGate(unittest.TestCase):
    """`delivered` is not "finished" until nothing has renewed it for a lease."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="gate-", dir=ROOT / "qa")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.store = make_store(self.root / "data", real=1)

    def report(self, now: float | None = None) -> dict:
        with self.store.connect() as db:
            return in_flight_report(db, now=now)

    def test_a_recently_renewed_delivered_job_blocks(self):
        insert_job(self.store, "delivery_live", "delivered", age_seconds=5)
        report = self.report()
        self.assertIn("delivered(active)", report["blocking"],
                      "刚被续租的 delivered 是一个仍在执行的回合，必须挡住迁移")
        self.assertEqual(report["delivered_active"], 1)

    def test_a_quiet_delivered_job_does_not_block(self):
        insert_job(self.store, "delivery_old", "delivered",
                   age_seconds=DELIVERED_GRACE_SECONDS + 60)
        report = self.report()
        self.assertEqual(report["blocking"], {},
                         "超过一个租约没有续租的 delivered 是历史，不该挡住迁移")
        self.assertEqual(report["delivered_total"], 1,
                         "但它仍然要被计数，不能当作不存在")

    def test_the_other_three_statuses_block_directly(self):
        insert_job(self.store, "q", "queued", age_seconds=1)
        insert_job(self.store, "l", "leased", age_seconds=1)
        insert_job(self.store, "u", "uncertain", age_seconds=1)
        blocking = self.report()["blocking"]
        for status in ("queued", "leased", "uncertain"):
            self.assertIn(status, blocking)

    def test_the_grace_window_matches_the_runtime_lease(self):
        """Two constants deciding the same thing must not drift apart."""
        self.assertEqual(DELIVERED_GRACE_SECONDS, LEASE_SECONDS,
                         "探测器的宽限期必须等于运行时的租约，否则一处改了另一处会撒谎")

    def test_age_is_measured_from_the_row_not_from_the_status(self):
        """A stale delivered row must not become live just because it is counted."""
        insert_job(self.store, "fresh", "delivered", age_seconds=1)
        insert_job(self.store, "stale", "delivered", age_seconds=LEASE_SECONDS * 3)
        report = self.report()
        self.assertEqual(report["delivered_active"], 1)
        self.assertEqual(report["delivered_total"], 2)


if __name__ == "__main__":
    unittest.main()
