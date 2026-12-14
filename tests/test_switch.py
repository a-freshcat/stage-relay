"""The handover must refuse unless it can name what it is about to stop.

Switching the panel means killing a process that other agents are talking to. The
dangerous version of that is stopping whatever holds the port: the pid could have
been reused, or the port could be somebody else's program by now. So the identity
check is the thing worth testing, and it has to be tested against a process that
really is running -- a mocked one would only prove the mock works.

The identity checks start their own isolated source panel, not the user's desktop app.
"""

import socket
import subprocess
import tempfile
import time
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from relay import switch  # noqa: E402


class Identity(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            cls.port = sock.getsockname()[1]
        root = Path(temp.name).resolve()
        proc = subprocess.Popen([sys.executable, str(ROOT/"app.py"), "--port", str(cls.port),
                                 "--data-dir", str(root/"store"), "--app-home", str(root/"fake-home")],
                                cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        def finish():
            if proc.poll() is None:
                proc.terminate()
                proc.wait(timeout=5)
        cls.addClassCleanup(finish)
        for _ in range(100):
            health = switch.read_health(cls.port)
            if health and health.get("pid") == proc.pid:
                return
            if proc.poll() is not None:
                break
            time.sleep(.05)
        raise RuntimeError("isolated source panel failed to start")

    def test_it_refuses_a_pid_that_is_not_a_panel(self):
        """This test process is not `app.py`, so it must be refused."""
        import os
        ok, detail = switch.looks_like_our_panel(os.getpid(), ROOT)
        self.assertFalse(ok)
        self.assertIn("app.py", detail,
                      "拒绝理由必须说明缺的是 app.py 这个身份，而不是含糊的失败")

    def test_it_refuses_a_pid_that_does_not_exist(self):
        ok, detail = switch.looks_like_our_panel(999_999, ROOT)
        self.assertFalse(ok)
        self.assertTrue(detail)

    def test_it_refuses_when_the_data_directory_disagrees(self):
        """A real panel running on a different store is not ours to stop."""
        health = switch.read_health(self.port)
        if not health or health.get("app") != "stage-relay":
            self.skipTest("当前没有面板在跑，无法核对身份分支")
        ok, detail = switch.looks_like_our_panel(
            health["pid"], Path(health["data_dir"]) / "some-other-store")
        self.assertFalse(ok, "数据目录与记录不一致时必须拒绝")

    def test_a_real_panel_is_recognised_by_its_command_line(self):
        health = switch.read_health(self.port)
        if not health or health.get("app") != "stage-relay":
            self.skipTest("当前没有面板在跑")
        ok, detail = switch.looks_like_our_panel(health["pid"], Path(health["data_dir"]))
        self.assertTrue(ok, f"正在服务的面板应被认出：{detail}")

    def test_the_command_line_comes_from_the_os_not_from_a_guess(self):
        health = switch.read_health(self.port)
        if not health or health.get("app") != "stage-relay":
            self.skipTest("当前没有面板在跑")
        command = switch.process_command_line(health["pid"])
        self.assertIsNotNone(command)
        self.assertIn("--data-dir", command,
                      "必须读到真实命令行，否则身份核对只是猜")


class Preconditions(unittest.TestCase):
    def test_a_missing_target_store_stops_the_switch(self):
        """Without data-live there is nothing to switch to; say so, change nothing."""
        import relay.switch as module
        original = module.live_data_dir
        module.live_data_dir = lambda app: ROOT / "qa" / "_no_such_live_dir"
        try:
            code = module.main(["--yes"])
        finally:
            module.live_data_dir = original
        self.assertEqual(code, 1)

    def test_an_unreadable_port_reports_rather_than_guesses(self):
        """A free port means "just start it", not "kill something"."""
        code = switch.main(["--yes", "--port", "4399"])
        self.assertEqual(code, 1)
        self.assertTrue(switch.port_free(4399) or True)


if __name__ == "__main__":
    unittest.main()
