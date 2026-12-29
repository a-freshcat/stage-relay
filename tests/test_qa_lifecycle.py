"""The actual measurement script must leave no database directory behind."""

import io
import runpy
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from relay.domain import Store


QA = Path(__file__).resolve().parents[1] / "qa"
SCRIPT = QA / "resolve_fanout_measure.py"


class QALifecycle(unittest.TestCase):
    def run_measurement(self, fail):
        original_init = Store.__init__
        original_mkdtemp = tempfile.mkdtemp
        seen = []

        def create_store(store, path):
            seen.append(Path(path).parent)
            original_init(store, path)
            if fail:
                raise RuntimeError("injected QA setup failure")

        with tempfile.TemporaryDirectory(dir=QA) as test_root:
            # Contain the old bug too: the test itself cleans up on a regression.
            def isolated_mkdtemp(suffix=None, prefix=None, dir=None):
                return original_mkdtemp(suffix=suffix, prefix=prefix, dir=test_root)

            with (patch.object(tempfile, "mkdtemp", side_effect=isolated_mkdtemp),
                  patch.object(Store, "__init__", create_store),
                  patch.object(sys, "path", [str(QA), *sys.path]),
                  patch.object(sys, "argv", [str(SCRIPT), "0"]),
                  redirect_stdout(io.StringIO()) as output):
                if fail:
                    with self.assertRaisesRegex(RuntimeError, "injected QA setup failure"):
                        runpy.run_path(str(SCRIPT), run_name="__main__")
                else:
                    runpy.run_path(str(SCRIPT), run_name="__main__")
                    self.assertIn("TOTAL wakes for one plain resolution:", output.getvalue())
            self.assertEqual(len(seen), 1)
            self.assertFalse(seen[0].exists(), f"QA left its scratch directory: {seen[0].name}")

    def test_cleanup_on_success(self):
        self.run_measurement(fail=False)

    def test_cleanup_when_store_setup_raises(self):
        self.run_measurement(fail=True)
