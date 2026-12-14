"""A packaged build must resolve the repository's live store, not an old build's.

The failure this guards against was reported from a real double-click: the v0.1.5
exe under `release/StageRelay-0.1.5/Stage Relay` resolved its data directory to
`release/StageRelay-0.3.1-codex-dsh/Stage Relay/data`, then refused to open because
the running panel served `data-live`:

    RuntimeError: 端口 4318 已被另一个 Stage Relay 占用，它加载的是：...\\data-live
    本次请求的是：...\\release\\StageRelay-0.3.1-codex-dsh\\Stage Relay\\data

`application_dir()` returns the executable's folder for a frozen build, so
`<app>/data-live` lands *inside the release tree*. The repository's store is the
release tree's parent, and that had to be a candidate.

The fix is checked three ways, because each could silently pass:

* a packaged app resolves to the repository store;
* a source run is unaffected -- the added path duplicates its first candidate and
  must be deduped, not become a second entry that competes;
* the pending/authoritative rules still decide on top, so this does not reopen the
  "copy activates itself" or "migration silently reverts" holes.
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
from relay.live import LIVE_DIR_NAME, live_data_dir, mark_authoritative  # noqa: E402
from relay.storage import (  # noqa: E402
    DATABASE_NAME, default_data_dir, release_root, store_candidates, summarize,
)

FROZEN = ROOT / "release" / "StageRelay-0.1.5" / "Stage Relay"


def make_store(directory: Path, real: int = 1) -> Store:
    directory.mkdir(parents=True, exist_ok=True)
    store = Store(directory / DATABASE_NAME)
    store.apply("demo_create", {})
    for index in range(real):
        store.apply("project_create", {
            "title": f"真实任务{index}", "goal": "g", "workspace": str(directory),
        })
    return store


class FrozenResolution(unittest.TestCase):
    def test_a_packaged_build_offers_the_repository_live_store(self):
        """The exact defect: the repo's data-live must be a candidate."""
        if not FROZEN.is_dir():
            self.skipTest("没有打包目录可供核对")
        candidates = [p.resolve() for p in store_candidates(app_dir=FROZEN)]
        self.assertIn((ROOT / LIVE_DIR_NAME).resolve(), candidates,
                      "打包程序必须把仓库根的 data-live 当候选，否则会退回旧库")

    def test_the_packaged_build_chooses_it(self):
        if not FROZEN.is_dir() or not (ROOT / LIVE_DIR_NAME / DATABASE_NAME).is_file():
            self.skipTest("缺少打包目录或真实库，无法核对")
        chosen = default_data_dir(app_dir=FROZEN)
        self.assertEqual(chosen.resolve(), (ROOT / LIVE_DIR_NAME).resolve(),
                         "打包后仍应选仓库的 data-live，而不是 release 里的旧库")

    def test_the_release_root_parent_is_what_gets_added(self):
        if not FROZEN.is_dir():
            self.skipTest("没有打包目录")
        root = release_root(FROZEN)
        self.assertIsNotNone(root)
        self.assertIn((root.parent / LIVE_DIR_NAME).resolve(),
                      [p.resolve() for p in store_candidates(app_dir=FROZEN)])

    def test_a_source_run_does_not_gain_a_duplicate(self):
        """The added path must be deduped, or a source run gets a competing twin."""
        candidates = [p.resolve() for p in store_candidates(app_dir=ROOT)]
        live = (ROOT / LIVE_DIR_NAME).resolve()
        self.assertEqual(candidates.count(live), 1,
                         "源码运行时 data-live 只能出现一次")

    def test_a_copied_elsewhere_exe_does_not_claim_somebody_elses_store(self):
        """The inference is "release's parent owns the store" -- it must not guess
        a store that does not exist, and must not reach into another tree."""
        with tempfile.TemporaryDirectory(prefix="copied-", dir=ROOT / "qa") as tmp:
            elsewhere = Path(tmp).resolve() / "release" / "StageRelay-0.1.5" / "Stage Relay"
            elsewhere.mkdir(parents=True)
            root = release_root(elsewhere)
            added = root.parent / LIVE_DIR_NAME
            self.assertFalse(added.exists())
            self.assertNotEqual(added.resolve(), (ROOT / LIVE_DIR_NAME).resolve(),
                                "不能把别处的 exe 指到本仓库的库")


class RulesStillApply(unittest.TestCase):
    """The new candidate must not reopen the holes fixed earlier."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="frozen-rules-", dir=ROOT / "qa")
        self.addCleanup(self.temp.cleanup)
        self.repo = Path(self.temp.name).resolve() / "repo"
        self.frozen = self.repo / "release" / "StageRelay-0.1.5" / "Stage Relay"
        self.frozen.mkdir(parents=True)
        self.live = self.repo / LIVE_DIR_NAME
        self.old = self.repo / "release" / "StageRelay-0.3.1-t" / "Stage Relay" / "data"
        self.old.mkdir(parents=True)

    def test_an_unswitched_copy_is_not_activated_from_a_packaged_app(self):
        make_store(self.live, real=3)      # richer, but never switched to
        make_store(self.old, real=1)
        chosen = default_data_dir(app_dir=self.frozen)
        self.assertEqual(chosen.resolve(), self.old.resolve(),
                         "未切换的 data-live 不能因为打包程序而抢先激活")
        self.assertFalse(summarize(self.live)["authoritative"])

    def test_a_switched_store_wins_from_a_packaged_app(self):
        make_store(self.live, real=1)
        make_store(self.old, real=3)
        mark_authoritative(self.live, "test")
        later = time.time() + 500
        os.utime(self.old / DATABASE_NAME, (later, later))
        self.assertEqual(default_data_dir(app_dir=self.frozen).resolve(),
                         self.live.resolve(),
                         "已切换的库即使项目更少、旧库 mtime 更新，也必须赢")


if __name__ == "__main__":
    unittest.main()
