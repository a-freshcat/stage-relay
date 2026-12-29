"""The launcher must be something cmd.exe can actually execute.

The failure this guards against was not a wrong message, it was the entry point
not running: Chinese text placed inside an `if` block and after a `rem` line made
cmd.exe split the guard apart under `chcp 65001`, so `if not "%RC%"=="0"` became a
command called `not`, and the exit code turned into 9009.

So there are two things to keep honest, and both are checked against the real
shell rather than by reading the source:

* the file is ASCII-only, with CRLF line endings, and matches its generator;
* running it through cmd.exe reaches `app.py` and returns that program's code.
"""

import socket
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LAUNCHER = ROOT / "启动 Stage Relay.cmd"
DEFAULT_PORT = 4318
LAUNCH_TIMEOUT = 60


def panel_is_listening(port: int = DEFAULT_PORT) -> bool:
    """True when something already answers on the launcher's default port.

    Without a running panel, a bare launch would start a real server that never
    exits (and open a window), which is what used to hang the suite.
    """
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.5):
            return True
    except OSError:
        return False


def run_launcher(*extra: str) -> tuple[int, str]:
    """Run the real launcher with stdin closed, so `pause` cannot block."""
    completed = subprocess.run(
        ["cmd", "/c", "call", str(LAUNCHER), *extra],
        cwd=str(ROOT), capture_output=True, stdin=subprocess.DEVNULL,
        timeout=LAUNCH_TIMEOUT,
    )
    raw = completed.stdout + completed.stderr
    return completed.returncode, raw.decode("utf-8", "replace")


class ShellForm(unittest.TestCase):
    def test_the_file_is_ascii_only(self):
        raw = LAUNCHER.read_bytes()
        offenders = [i for i, byte in enumerate(raw) if byte > 127]
        self.assertEqual(offenders, [],
                         "cmd.exe 在 chcp 65001 下会解析错多字节文本，启动器必须纯 ASCII")

    def test_it_uses_crlf(self):
        raw = LAUNCHER.read_bytes()
        lone_lf = raw.replace(b"\r\n", b"").count(b"\n")
        self.assertEqual(lone_lf, 0, "cmd 需要 CRLF，否则 goto 与块内标签不可靠")

    def test_it_matches_its_generator(self):
        """A hand edit that reintroduces Chinese into a block must fail here."""
        completed = subprocess.run(
            [sys.executable, str(ROOT / "qa" / "make_launcher.py"), "--check"],
            cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8",
        )
        self.assertEqual(completed.returncode, 0,
                         f"启动器与生成器不一致：{completed.stdout}{completed.stderr}")

    def test_no_chinese_after_a_rem_or_inside_a_block(self):
        """The exact shape that broke: multi-byte text in a script context."""
        for number, line in enumerate(LAUNCHER.read_text(encoding="utf-8").splitlines(), 1):
            stripped = line.strip()
            if not stripped or stripped.startswith("::"):
                continue
            self.assertTrue(
                all(ord(ch) < 128 for ch in line),
                f"第 {number} 行含非 ASCII 字符：{line!r}",
            )


class Behaviour(unittest.TestCase):
    def test_it_reaches_app_py_and_passes_arguments(self):
        code, out = run_launcher("--help")
        self.assertEqual(code, 0, f"启动器不能以非零码退出：\n{out}")
        self.assertIn("启动器代码版本", out)
        self.assertIn("usage: app.py", out, "参数必须真的交给 app.py")
        self.assertNotIn("SyntaxError", out)
        self.assertNotIn("\ufffd", out, "重定向时不能出现乱码")

    def test_a_version_mismatch_offers_the_switch_instead_of_failing(self):
        """Return code 3 means "ask", and the launcher must ask.

        With no stdin the offer is declined; the point is that the launcher reached
        the handover step rather than stopping at a dead end.
        """
        if not panel_is_listening():
            self.skipTest("当前没有面板在跑，无法验证版本不一致分支（且裸启动会常驻，不在测试里启动）")
        try:
            code, out = run_launcher()
        except subprocess.TimeoutExpired:
            self.fail(f"已有面板时启动器应在 {LAUNCH_TIMEOUT}s 内交接或退出，而不是常驻")
        if "已在运行" not in out:
            self.skipTest("当前没有面板在跑，无法验证版本不一致分支")
        self.assertEqual(code, 0, "用户取消切换不是失败")
        if "现在跑的是" in out:
            self.assertIn("切换会结束 pid", out,
                          "版本不一致时必须给出可执行的切换，而不是让人自己找进程")
            self.assertIn("已取消", out, "没有输入时应视为取消")

    def test_it_never_sends_the_user_into_release(self):
        text = LAUNCHER.read_text(encoding="utf-8")
        for needle in ("release\\", "release/", "StageRelay-0.1", "StageRelay-0.3"):
            self.assertNotIn(needle, text, "启动器不能让用户在 release 下挑文件夹")


if __name__ == "__main__":
    unittest.main()
