import tempfile
import unittest
from pathlib import Path
from uuid import uuid4

from relay.desktop_binding import (
    DesktopProjectUnverified, ProjectIdentity, require_bound_project,
)


class DesktopBindingTest(unittest.TestCase):
    def test_payload_is_not_released_to_wrong_or_unverified_project(self):
        with tempfile.TemporaryDirectory() as a, tempfile.TemporaryDirectory() as b:
            expected = ProjectIdentity(str(uuid4()), Path(a))
            dispatches = []

            def synthetic_send(observed):
                require_bound_project(expected, observed)
                dispatches.append("synthetic OK")

            for wrong in (
                None,
                ProjectIdentity(str(uuid4()), Path(a)),
                ProjectIdentity(expected.project_id, Path(b)),
                ProjectIdentity(expected.project_id, Path(a) / "missing"),
                ProjectIdentity(expected.project_id, Path(".")),
                ProjectIdentity("current", Path(a)),
            ):
                with self.subTest(wrong=wrong):
                    with self.assertRaises(DesktopProjectUnverified):
                        synthetic_send(wrong)
            self.assertEqual(dispatches, [])
            synthetic_send(expected)
            self.assertEqual(dispatches, ["synthetic OK"])
