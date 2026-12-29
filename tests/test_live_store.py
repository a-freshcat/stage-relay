"""The live store must not live inside a build directory.

`release/` is disposable: builds are rebuilt, replaced and deleted. The store
holding the user's projects is not. Before this, both lived in the same tree, and
the visible symptom was a double-clicked exe loading a database that was not the
one the user was working in.

Four properties matter, and each one was a real way to lose work:

1. `data-live` is a candidate at all -- before, it was not, so a migrated store
   would have been invisible and the panel would have kept loading the old one.
2. **Before** the switch it must not win. A copy taken while the old panel is still
   running is a snapshot; preferring it silently drops every event written after
   the copy. The marker file is what distinguishes the two.
3. **After** the switch it must win outright, not merely tie-break on counts. A
   counter-example found in review: archive one project and the old store holds
   more real work than the migrated one, so a count-based rule would reload the
   old directory and silently revert the migration.
4. `data-live` must still be reported honestly when it holds nothing real.
"""

import os
import shutil
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from relay.domain import Store  # noqa: E402
from relay.live import live_data_dir, mark_authoritative  # noqa: E402
from relay.storage import default_data_dir, store_candidates, summarize  # noqa: E402


def make_store(directory: Path, real: int) -> Store:
    store = Store(directory / "workspace.sqlite3")
    store.apply("demo_create", {})
    for index in range(real):
        store.apply("project_create", {
            "title": f"真实任务{index}", "goal": "迁移后必须仍然找到",
            "workspace": str(directory),
        })
    return store


class LiveStore(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="live-store-", dir=ROOT / "qa")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        assert self.root.is_relative_to((ROOT / "qa").resolve())
        self.release_store = self.root / "release" / "StageRelay-0.3.1-t" / "Stage Relay" / "data"
        self.release_store.mkdir(parents=True)

    def migrate_copy(self, live_projects: int = 1, old_projects: int = 1) -> Path:
        """A copy in data-live, without the switch marker unless the test sets it."""
        make_store(self.release_store, old_projects)
        live = live_data_dir(self.root)
        live.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(self.release_store / "workspace.sqlite3", live / "workspace.sqlite3")
        return live

    def test_data_live_is_a_candidate(self):
        self.assertIn(live_data_dir(self.root), store_candidates(app_dir=self.root),
                      "data-live 必须是候选，否则迁移后的库永远选不到")

    def test_a_copy_is_not_preferred_before_the_switch(self):
        """The snapshot case: events written after the copy must not go missing."""
        live = self.migrate_copy()
        chosen = default_data_dir(app_dir=self.root)
        self.assertEqual(chosen, self.release_store,
                         "切换之前，拷贝出来的快照不能抢占正在写入的源库")
        self.assertFalse(summarize(live)["authoritative"])

    def test_a_switched_store_wins_even_when_the_old_one_has_more_projects(self):
        """The counter-example from review: archiving must not revert the switch.

        `data-live` ends up with fewer real projects than the old store, which even
        has a newer mtime. A count-based rule would reload the old directory; the
        pinned store must still be chosen. The migrated store is built smaller from
        the start rather than edited afterwards, so the test does not depend on any
        mutation API.
        """
        live = live_data_dir(self.root)
        live.mkdir(parents=True)
        make_store(live, real=1)                  # what survives the migration
        make_store(self.release_store, real=3)    # the old store, more work
        mark_authoritative(live, "test switch")
        later = time.time() + 500
        os.utime(self.release_store / "workspace.sqlite3", (later, later))

        chosen = default_data_dir(app_dir=self.root)
        self.assertEqual(chosen, live,
                         "已切换的 data-live 必须固定胜出，不能按项目数重新竞选")
        self.assertEqual(summarize(live)["real_projects"], 1)
        self.assertEqual(summarize(self.release_store)["real_projects"], 3)

    def test_a_half_copied_live_store_does_not_beat_the_intact_source(self):
        """A pending copy that lost projects must not outrank the store it came from."""
        make_store(self.release_store, real=2)
        live = live_data_dir(self.root)
        live.mkdir(parents=True)
        make_store(live, real=0)  # demo only: the copy failed part-way
        self.assertEqual(default_data_dir(app_dir=self.root), self.release_store,
                         "未切换的 data-live 只拿到 demo 时不能抢占真实库")

    def test_the_marker_only_counts_for_the_live_directory(self):
        """A marker in some other directory is meaningless, not a promotion."""
        other = self.root / "elsewhere"
        make_store(other, real=1)
        (other / ".authoritative").write_text("x\n", encoding="utf-8")
        self.assertFalse(summarize(other)["authoritative"])
        make_store(self.release_store, real=1)
        self.assertEqual(default_data_dir(app_dir=self.root), self.release_store)

    def test_a_pending_copy_containing_more_work_still_does_not_win(self):
        """Even a *better* pending copy must wait: the source is still being written."""
        make_store(self.release_store, real=1)
        live = live_data_dir(self.root)
        live.mkdir(parents=True)
        make_store(live, real=5)
        self.assertEqual(default_data_dir(app_dir=self.root), self.release_store,
                         "未切换的拷贝一律等待，避免丢切换前写入的事件")


if __name__ == "__main__":
    unittest.main()
