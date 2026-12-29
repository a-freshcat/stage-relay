import unittest
from unittest.mock import patch

from relay import native_apps
from relay.domain import Invalid


class ApplicationLaunch(unittest.TestCase):
    def test_dsh_start_menu_shortcut_is_opened_by_windows_shell(self):
        target = r"C:\Start Menu\DeepSeek Harness.lnk"
        with (patch.object(native_apps.os, "name", "nt"),
              patch.object(native_apps, "application_target", return_value=target),
              patch.object(native_apps.os, "startfile", create=True) as start,
              patch.object(native_apps.subprocess, "Popen") as popen):
            self.assertTrue(native_apps.open_application("dsh")["opened"])
        start.assert_called_once_with(target)
        popen.assert_not_called()

    def test_shell_failure_explains_that_dsh_could_not_be_opened(self):
        failure = OSError("Windows rejected launcher")
        failure.winerror = 193
        with (patch.object(native_apps.os, "name", "nt"),
              patch.object(native_apps, "application_target", return_value="DSH.lnk"),
              patch.object(native_apps.os, "startfile", side_effect=failure, create=True)):
            with self.assertRaisesRegex(Invalid, "未能打开 DSH.*193"):
                native_apps.open_application("dsh")
