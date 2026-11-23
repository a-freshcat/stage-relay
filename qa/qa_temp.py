"""Lifetimes for one-shot QA runs. Never reuse a previous run's directory."""

import os
import shutil
import subprocess
import time
from contextlib import contextmanager
from functools import partial
from pathlib import Path
from tempfile import TemporaryDirectory, mkdtemp


QA_ROOT = Path(__file__).resolve().parent


def system_tool(name):
    return str(Path(os.environ["SystemRoot"]) / "System32" / name)


def scratch(prefix):
    # Keep the directory in the writable QA tree even when Windows sandboxing
    # redirects the system temp directory somewhere SQLite cannot use.
    return TemporaryDirectory(prefix=f"qa-run-{prefix}-", dir=QA_ROOT)


def stop_process(process):
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)


def stop_panel_tree(process):
    if process.poll() is not None:
        return
    # Terminating the panel alone leaves WebView descendants able to write
    # their cache after the directory has already been removed.
    result = subprocess.run(
        [system_tool("taskkill.exe"), "/PID", str(process.pid), "/T", "/F"],
        capture_output=True, timeout=10, creationflags=subprocess.CREATE_NO_WINDOW,
    )
    if result.returncode:
        raise RuntimeError(f"Could not stop the test panel's process tree (PID {process.pid}).")
    process.wait(timeout=5)


def remove_panel_scratch(data):
    if data.parent != QA_ROOT or data.resolve() != data:
        raise RuntimeError(f"QA directory changed location: {data}")
    deadline = time.monotonic() + 10
    while True:
        try:
            shutil.rmtree(data)
            return
        except PermissionError as exc:
            # WebView can still be closing its cache after the panel exits.
            if getattr(exc, "winerror", None) not in {5, 32, 33} or time.monotonic() >= deadline:
                raise
            time.sleep(0.25)


@contextmanager
def packaged_panel(exe, port):
    exe = Path(exe).resolve(strict=True)
    data = Path(mkdtemp(prefix=f"qa-run-{exe.parent.parent.name}-", dir=QA_ROOT))
    process = None
    try:
        startup = subprocess.STARTUPINFO()
        startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        startup.wShowWindow = 0
        process = subprocess.Popen(
            [str(exe), "--port", str(port), "--data-dir", str(data),
             "--app-home", str(data / "fake-home")],
            startupinfo=startup, creationflags=subprocess.CREATE_NO_WINDOW,
        )
        yield data, partial(check_panel_data, data=data, process=process, port=port)
    finally:
        if process is not None:
            # If stopping fails, leave its data alone.
            stop_panel_tree(process)
        remove_panel_scratch(data)


def check_panel_data(health, *, data, process, port):
    actual = health.get("data_dir")
    if actual:
        matches = Path(actual).resolve() == data.resolve()
    else:
        # Older packaged releases do not advertise data_dir. Verify the
        # actual TCP listener belongs to the child, before sending any writes.
        table = subprocess.run(
            [system_tool("netstat.exe"), "-ano", "-p", "tcp"], capture_output=True,
            check=True, timeout=5, creationflags=subprocess.CREATE_NO_WINDOW,
        )
        owners = {
            row[-1] for line in table.stdout.splitlines()
            if len(row := line.split()) >= 5
            and row[1] == f"127.0.0.1:{port}".encode()
            and row[2] == b"0.0.0.0:0"
        }
        matches = owners == {str(process.pid).encode()} and (data / "workspace.sqlite3").is_file()
    if not matches or process.poll() is not None:
        raise RuntimeError("The responding panel does not own this test's data directory.")
