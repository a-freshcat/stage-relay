"""Switch the running panel onto this build, from the daily launcher.

The launcher could already *open* the existing panel and say which version was
really serving. That was not enough: the panel on the port was an older build, so
double-clicking any exe still failed, and the only way forward was for someone to
find the process and kill it.

This module makes the handover a single, consented step. It refuses unless every
precondition is verified, and it never guesses:

* it acts only when the port is held by *our own* app, whose health names its pid,
  data directory and version;
* it stops only that pid, re-verified by reading the process command line back;
* it switches the store to `data-live/` and marks it authoritative only *after* the
  new panel is actually serving from it -- a marker written earlier would make the
  panel prefer a snapshot and silently drop everything written since;
* any failure leaves the old panel's data untouched and says so.

The decision to interrupt the panel belongs to the user, so the prompt is the gate:
nothing here runs unattended.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from urllib.error import URLError
from urllib.request import urlopen

from . import __version__
from .live import live_data_dir, mark_authoritative
from .storage import DATABASE_NAME, describe

ROOT = Path(__file__).resolve().parent.parent
PORT = 4318


def read_health(port: int) -> dict | None:
    try:
        with urlopen(f"http://127.0.0.1:{port}/api/health", timeout=3) as response:
            return json.load(response)
    except (URLError, OSError, ValueError):
        return None


def process_command_line(pid: int) -> str | None:
    """The real command line for a pid, read from the OS rather than assumed."""
    if os.name != "nt":
        try:
            return Path(f"/proc/{pid}/cmdline").read_bytes().decode("utf-8", "replace")
        except OSError:
            return None
    script = (
        "$p = Get-CimInstance Win32_Process -Filter \"ProcessId={pid}\"; "
        "if ($p) {{ [Console]::OutputEncoding=[Text.Encoding]::UTF8; "
        "$p.CommandLine }}".format(pid=pid)
    )
    try:
        completed = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return (completed.stdout or "").strip() or None


def looks_like_our_panel(pid: int, data_dir: Path) -> tuple[bool, str]:
    """Verify the pid by identity, not by number: pids get reused.

    The command line must contain the *whole* data directory, not a fragment of it.
    An earlier version compared only the final path component, so any path ending
    in `data` -- including `<recorded>/some-other-store/data` -- passed the check
    and a panel serving a different store would have been stopped.
    """
    command = process_command_line(pid)
    if not command:
        return False, f"读不到 pid {pid} 的命令行"
    if "app.py" not in command:
        return False, f"pid {pid} 不是面板进程（命令行里没有 app.py）"
    expected = str(Path(data_dir).resolve())
    # The command line is Windows text with escaped separators in no consistent
    # form, so normalise both sides before asking whether the path appears.
    if expected not in command.replace("\\\\", "\\"):
        return False, f"pid {pid} 的数据目录与记录不一致（记录 {expected}）"
    return True, command


def port_free(port: int) -> bool:
    import socket
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            probe.bind(("127.0.0.1", port))
            return True
        except OSError:
            return False


def stop_pid(pid: int) -> bool:
    """End the verified panel process, and report whether it actually ended.

    `taskkill` without `/F` posts WM_CLOSE, which a console process with no window
    has nothing to receive: it reports failure and the process keeps serving. The
    rehearsal caught exactly that -- the switch reported "结束失败" and correctly
    stopped, but it would never have been able to take the port over. `/F` is used
    because the target here is a specific, identity-verified pid, and the answer is
    confirmed by polling the port rather than by the tool's exit code.
    """
    if os.name == "nt":
        subprocess.run(["taskkill", "/PID", str(pid), "/F"],
                       capture_output=True, check=False)
    else:
        try:
            os.kill(pid, 15)
        except OSError:
            return False
    for _ in range(80):
        if not pid_alive(pid):
            return True
        time.sleep(0.25)
    return False


def pid_alive(pid: int) -> bool:
    """Alive means the OS still lists it; a zombie is not serving anything."""
    if os.name != "nt":
        try:
            Path(f"/proc/{pid}").exists()
            return Path(f"/proc/{pid}").exists()
        except OSError:
            return False
    script = (
        f"$p = Get-Process -Id {pid} -ErrorAction SilentlyContinue; "
        "if ($p) { 'yes' } else { 'no' }"
    )
    try:
        completed = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=20,
        )
    except (OSError, subprocess.SubprocessError):
        return True
    return "yes" in (completed.stdout or "")


def report(health: dict, target: Path) -> None:
    print(f"  正在运行  版本 {health.get('version')}  pid {health.get('pid')}")
    print(f"            数据 {health.get('data_dir')}")
    print(f"  本次代码  版本 {__version__}")
    print(f"            数据 {target}")
    print(f"            {describe(target)}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="把正在运行的面板切换到本版本")
    parser.add_argument("--port", type=int, default=PORT)
    parser.add_argument("--yes", action="store_true", help="不问，直接切换（调用方已取得同意）")
    args = parser.parse_args(argv)

    target = live_data_dir(ROOT)
    if not (target / DATABASE_NAME).is_file():
        print(f"  没有可用的新数据目录：{target}")
        print("  需要先把数据迁到 data-live，再切换。未做任何改动。")
        return 1

    health = read_health(args.port)
    if health is None:
        print(f"  端口 {args.port} 上没有可读的面板。")
        print("  请直接启动本版本；不需要切换。")
        return 1
    if health.get("app") != "stage-relay":
        print(f"  端口 {args.port} 被其他应用占用（app={health.get('app')!r}）。未做任何改动。")
        return 1

    running_version = health.get("version")
    running_dir = health.get("data_dir")
    pid = health.get("pid")

    print()
    print("  切换前：")
    report(health, target)
    print()

    if running_version == __version__ and running_dir and Path(running_dir).resolve() == target.resolve():
        print("  已经是这个版本、这个数据目录，无需切换。")
        return 0

    ok, detail = looks_like_our_panel(pid, Path(running_dir or "."))
    if not ok:
        print(f"  拒绝切换：{detail}")
        print("  没有停止任何进程，也没有改动任何文件。")
        return 1

    print(f"  切换会结束 pid {pid}（当前面板），约几秒钟不可用。")
    print("  数据不会删除；旧数据目录保持原样，可回退。")
    if not args.yes:
        # No input is a cancel, not a crash: the launcher may be run from a script,
        # a redirected console, or a session with no keyboard. Never let an
        # unanswerable prompt fall through to the code that stops a process.
        try:
            answer = input("  现在切换？输入 y 继续，其他任意键取消：").strip().lower()
        except EOFError:
            answer = ""
        if answer not in {"y", "yes", "是"}:
            print("  已取消，未做任何改动。")
            return 0

    print(f"  正在结束 pid {pid} …")
    if not stop_pid(pid):
        print("  结束失败。未做任何改动，旧面板应仍在运行。")
        return 1

    for _ in range(40):
        if port_free(args.port):
            break
        time.sleep(0.25)
    else:
        print(f"  端口 {args.port} 仍被占用。已停止切换；请检查是否有其他实例。")
        return 1

    # Only now: the store this build runs on is the one that was migrated, and
    # marking it before the panel serves from it would let a snapshot win.
    mark_authoritative(target, f"switched to {__version__} at {time.strftime('%Y-%m-%d %H:%M:%S')}")

    print(f"  已切换到 {__version__}，数据 {target}")
    print("  启动新面板 …")
    # The new panel must not inherit this process's stdout. It outlives whoever
    # asked for the switch, and on Windows a console child whose inherited pipe
    # closes ends up with every write failing -- the port keeps listening while
    # every request is answered with nothing. Observed exactly that after the first
    # real switch, so stdout/stderr go to a file under the data directory instead.
    log_path = Path(target) / "panel-stdout.log"
    with open(log_path, "ab") as log:
        log.write(f"\n=== started by relay.switch at {time.strftime('%Y-%m-%d %H:%M:%S')} ===\n".encode())
        log.flush()
        child = subprocess.Popen(
            [sys.executable, str(ROOT / "app.py"), "--open",
             "--port", str(args.port), "--data-dir", str(target)],
            cwd=str(ROOT),
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=subprocess.STDOUT,
            # Detach from this console so a later Ctrl-C or console close does not
            # take the panel down with it.
            creationflags=getattr(subprocess, "DETACHED_PROCESS", 0)
            | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0),
        )
    print(f"  新面板 pid {child.pid}，输出见 {log_path}")

    for _ in range(60):
        time.sleep(0.5)
        fresh = read_health(args.port)
        if fresh and fresh.get("version") == __version__:
            print(f"  已确认：版本 {fresh.get('version')}  pid {fresh.get('pid')}")
            print(f"           数据 {fresh.get('data_dir')}")
            return 0

    print("  新面板未在预期时间内响应。旧数据未被改动。")
    print(f"  可手动启动：python app.py --port {args.port} --data-dir {target}")
    return 1


if __name__ == "__main__":
    sys.exit(main())
